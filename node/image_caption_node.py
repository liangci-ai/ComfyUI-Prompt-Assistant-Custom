"""
图像反推（图片反推提示词）节点 - V3 版本

V3 迁移说明：
    - 继承 VLMNodeBase + io.ComfyNode
    - INPUT_TYPES → define_schema()
    - IS_CHANGED → fingerprint_inputs()
    - def analyze_image(self, ...) → @classmethod execute(cls, ...)

功能说明：
    - 支持单张图像输入
    - 支持动态多图输入（io.Autogrow，与 MiniMax H3 相同：接图后在下方自动新增 image_0/image_1...）
    - 多图默认一次 API 调用；可选逐图独立调用
    - 支持 IMAGE batch 输入：逐帧独立调用 VLM，输出合并文本 + 字符串列表
    - 三个输出端口（含实际发送尺寸 image_size）：
        · caption_text  (STRING)      - 所有结果用 "\\n---\\n" 合并的完整文本
        · caption_list  (STRING List) - 每次调用一项（is_output_list=True）
        · image_size    (STRING)      - 每张图实际发送的尺寸与 JPEG 大小
"""

from typing import Any, Dict, List, Optional, Tuple

import torch
from comfy.model_management import InterruptProcessingException
from comfy_api.latest import io

from ..services.vlm import VisionService
from ..services.caption_policy import CaptionPolicy, REQUEST_MODES, caption_mode, caption_limit
from ..utils.common import (
    format_api_error, format_model_with_thinking, generate_request_id,
    get_model_max_images, log_prepare, log_error, TASK_IMAGE_CAPTION, SOURCE_NODE,
    WARN_PREFIX,
    COMPRESS_MODES, COMPRESS_MODE_AUTO, format_image_sizes,
)
from ..services.thinking_control import (
    THINKING_LEVEL_DEFAULT,
    THINKING_LEVEL_OFF,
    THINKING_LEVELS,
)
from .base import VLMNodeBase


class ImageCaptionNode(VLMNodeBase, io.ComfyNode):
    """图像反推节点（V3），支持单张/动态多图/批量图像输入，输出合并文本与字符串列表"""

    # 动态附加图像端口数量上限（前端也会同步限制）
    MAX_DYNAMIC_IMAGES = 16

    @classmethod
    def define_schema(cls):
        # 动态获取服务列表
        service_options = cls.get_vlm_service_options()
        default_service = service_options[0] if service_options else "智谱"

        # 获取模板
        from ..config_manager import config_manager
        system_prompts = config_manager.get_system_prompts()

        vision_prompts = {}
        active_vision_id = None
        if system_prompts:
            vision_prompts = system_prompts.get('vision_prompts', {}) or {}
            active = system_prompts.get('active_prompts') or {}

        prompt_template_options = []
        id_to_display_name = {}
        for key, value in vision_prompts.items():
            show_in = value.get('showIn', ["frontend", "node"])
            if 'node' not in show_in:
                continue
            name = value.get('name', key)
            category = value.get('category', '')
            display_name = f"{category}/{name}" if category else name
            id_to_display_name[key] = display_name
            prompt_template_options.append(display_name)

        default_template_name = prompt_template_options[0] if prompt_template_options else "反推-自然语言"
        if system_prompts:
            active_vision_id = next((active.get(k) for k in ('vision_zh', 'vision_en', 'vision')
                                     if active.get(k) in id_to_display_name), None)
        if active_vision_id and active_vision_id in id_to_display_name:
            default_template_name = id_to_display_name[active_vision_id]

        if not prompt_template_options:
            prompt_template_options = ["反推-自然语言"]

        # 动态多图：ComfyUI 原生 Autogrow（与 comfyui-minimax-h3-audio-T8 的 ref_images 一致）
        # min=1 → 初始显示 image_0；连接后前端在下方自动扩展 image_1、image_2...
        image_autogrow = io.Autogrow.TemplatePrefix(
            input=io.Image.Input(
                "image",
                tooltip=(
                    "按从上到下顺序接入图像（image_0、image_1...）。"
                    "连接一张后会在下方自动新增空接口。"
                ),
            ),
            prefix="image_",
            min=1,
            max=cls.MAX_DYNAMIC_IMAGES,
        )

        return io.Schema(
            node_id="ImageCaptionNode",
            display_name="✨Image Caption (VLM)",
            category="✨Prompt Assistant",
            description=(
                "Extract text prompt from image(s) using Vision-Language Models. "
                "Supports native Autogrow multi-image inputs (image_0, image_1, ...)."
            ),
            inputs=[
                io.Autogrow.Input(
                    "images",
                    template=image_autogrow,
                    tooltip="动态图像输入：从上到下 image_0、image_1…，连接后自动在下方扩展",
                ),
                io.Combo.Input(
                    "multi_image_mode",
                    options=[
                        "合并（一次调用）",
                        "分别（每张独立）",
                        "Combined (One API Call)",
                        "Separate (Per Image)",
                    ],
                    default="合并（一次调用）",
                    tooltip=(
                        "合并：把所有已连接图像一次送给 VLM；"
                        "分别：每张图像单独反推。单端口批次始终逐帧。"
                    ),
                ),
                io.Combo.Input(
                    "rule",
                    options=prompt_template_options,
                    default=default_template_name,
                    tooltip=(
                        "反推规则模板：在「提示词小助手设置 → 提示词优化和反推规则修改」里编辑。"
                        "模板里的系统提示词就是本次发给视觉模型的指令"
                    )
                ),
                io.Boolean.Input(
                    "custom_rule",
                    default=False,
                    label_on="Enable",
                    label_off="Disable",
                    tooltip="打开后改用下面的「自定义规则内容」，忽略上面选择的规则模板"
                ),
                io.String.Input(
                    "custom_rule_content",
                    multiline=True,
                    default="",
                    tooltip=(
                        "临时的自定义规则内容，只在「自定义规则」打开时生效；"
                        "开关关闭时写在这里不会起作用"
                    )
                ),
                io.String.Input(
                    "user_prompt",
                    multiline=True,
                    default="",
                    tooltip=(
                        "附加给模型的用户消息，会拼在规则模板的系统提示词之后；"
                        "留空则只使用规则模板"
                    )
                ),
                # 发给 AI 前的图像压缩开关（只影响发出去的副本，不影响节点拿到的原图）
                io.Combo.Input(
                    "compress_mode",
                    options=list(COMPRESS_MODES),
                    default=COMPRESS_MODE_AUTO,
                    tooltip=(
                        "发给 AI 前的图像压缩策略。"
                        "自动：按图片数量阶梯压缩（1 张最长边 1024/JPEG 75，图越多越小）；"
                        "关闭：原尺寸 JPEG 95（长边超过 4096px 或总量过大时自动压缩）；"
                        "自定义：用下面「最大边长」「压缩质量」两项。"
                        "压缩只影响发给 AI 的副本，不影响本节点拿到的原图分辨率"
                    )
                ),
                io.Int.Input(
                    "compress_max_edge",
                    default=1024,
                    min=256,
                    max=8192,
                    step=64,
                    tooltip=(
                        "仅「自定义」压缩模式生效：长边等比缩放到该像素值（只缩不放）。"
                        "服务商像素上限一般是 4096~8000"
                    )
                ),
                io.Int.Input(
                    "compress_quality",
                    default=75,
                    min=40,
                    max=100,
                    step=5,
                    tooltip=(
                        "仅「自定义」压缩模式生效：JPEG 质量，越低体积越小、细节越少。"
                        "75 是体积与细节的常用平衡点"
                    )
                ),
                io.Combo.Input(
                    "vlm_service",
                    options=service_options,
                    default=default_service,
                    tooltip=(
                        "本次反推使用的视觉模型服务。"
                        "服务商与模型在设置里的「API 管理器」配置"
                    )
                ),
                # 思考档位（前端会按当前所选模型自动裁剪可选项）
                io.Combo.Input(
                    "thinking_level",
                    options=THINKING_LEVELS,
                    default=THINKING_LEVEL_DEFAULT,
                    tooltip="「默认」不发送思考参数；「关闭」只尝试抑制推理。低 / 中 / 高 / 超高 / max / ultra 按模型的思考参数风格转换，部分档位参数相同。API 管理器可限制档位。精简模式忽略本项。",
                ),
                io.Boolean.Input(
                    "ollama_auto_unload",
                    default=True,
                    label_on="Enable",
                    label_off="Disable",
                    tooltip="只对 Ollama 服务有效：生成结束后自动卸载模型，释放显存"
                ),
                io.Int.Input(
                    "seed",
                    default=0,
                    min=0,
                    max=0xffffffffffffffff,
                    control_after_generate=True,
                    tooltip=(
                        "不发送给模型，也不能保证结果相同。这个值只用于判断是否重跑："
                        "改成非固定值（randomize 等）会强制重新执行"
                    )
                ),
                # 追加在 seed 及 control_after_generate 之后，旧工作流的控件位置不变。
                io.Combo.Input(
                    'request_mode', options=list(REQUEST_MODES.values()), optional=True,
                    default=REQUEST_MODES['inherit'],
                    tooltip='节点 > 模型 > 全局。精简模式只发模型与消息，忽略思考档位、采样和 Token 上限。非流式仅适用于 OpenAI 兼容服务。',
                ),
            ],
            outputs=[
                # 合并文本（单张直接输出；多图/batch 时用 "\n---\n" 拼接）
                io.String.Output(
                    "caption_text",
                    tooltip="合并后的反推文本：单张直接输出，多张/多帧用「---」分隔拼接"
                ),
                # 每张/每帧独立结果列表（单张时为单元素列表）
                io.String.Output(
                    "caption_list",
                    is_output_list=True,
                    tooltip="每次调用一条结果。合并模式只有一条；分别模式或单口批次按顺序逐张返回。"
                ),
                # 本次实际发送给 AI 的图像尺寸（便于把 AI 给的坐标换算回原图）
                io.String.Output(
                    "image_size",
                    tooltip=(
                        "本次实际发送给 AI 的图像尺寸，例如 1536x2304→683x1024（缩放 0.445x）；"
                        "多图用分号分隔。若模型按发送图像像素输出坐标，各轴乘原尺寸/发送尺寸换回原图"
                    )
                ),
            ],
            hidden=[io.Hidden.unique_id],
        )

    # -------------------------------------------------------------------------
    # fingerprint_inputs（替代 IS_CHANGED）
    # -------------------------------------------------------------------------

    @classmethod
    def fingerprint_inputs(
        cls,
        images=None,
        multi_image_mode=None,
        rule=None,
        custom_rule=None,
        custom_rule_content=None,
        user_prompt=None,
        vlm_service=None,
        ollama_auto_unload=None,
        seed=None,
        compress_mode=None,
        compress_max_edge=None,
        compress_quality=None,
        thinking_level=None,
        image=None,
        request_mode=None,
        **extra_images
    ):
        """替代 V1 IS_CHANGED；按 Autogrow image_0.. 顺序指纹，兼容旧 image/image_N。"""
        import hashlib

        temp_rule_hash = hashlib.md5((custom_rule_content or "").encode('utf-8')).hexdigest()
        user_hint_hash = hashlib.md5((user_prompt or "").encode('utf-8')).hexdigest()

        slots = cls._iter_image_slots(images=images, image=image, **extra_images)
        image_hashes = [cls._compute_image_hash(tensor) for _, tensor in slots]
        # 保证空连接时也有稳定长度指纹
        if not image_hashes:
            image_hashes = [cls._compute_image_hash(None)]

        # 固定 seed 时，改了模型参数或规则也应使缓存失效，不记录密钥。
        settings = None
        if vlm_service:
            try:
                _, svc, cfg = cls._build_provider_config(vlm_service, ollama_auto_unload)
                mode = caption_mode(request_mode, cfg['caption_mode'])
                minimal = mode == 'minimal' and svc.get('type') not in ('gemini', 'anthropic', 'ollama')
                settings = (svc.get('type'), svc.get('enable_advanced_params'), svc.get('filter_thinking_output'),
                             cfg['base_url'], cfg['model'], cfg['temperature'], cfg['top_p'], cfg['thinking_style'],
                            tuple(cfg['thinking_levels']), repr(cfg['thinking_custom']), mode, cfg['max_tokens_mode'],
                            caption_limit(svc.get('type'), cfg['max_tokens'], svc.get('enable_advanced_params'),
                                          minimal, cfg['max_tokens_mode']))
            except ValueError:
                pass  # 配置不完整时由 execute 给出明确错误
        if rule and not custom_rule:
            try:
                temp_rule_hash = cls._build_prompt(rule, False, '', '')[0]
            except ValueError:
                temp_rule_hash = None  # 缓存检查阶段不报错，由 execute 提供可操作的提示。
        return hash((
            settings, request_mode,
            tuple(image_hashes),
            multi_image_mode,
            rule,
            bool(custom_rule),
            temp_rule_hash,
            user_hint_hash,
            vlm_service,
            bool(ollama_auto_unload),
            seed,
            compress_mode,
            compress_max_edge,
            compress_quality,
            thinking_level
        ))

    # -------------------------------------------------------------------------
    # 内部辅助
    # -------------------------------------------------------------------------

    @classmethod
    def _iter_image_slots(
        cls,
        images=None,
        image=None,
        **extra_images
    ) -> List[Tuple[str, Any]]:
        """按 image_0 → image_1 → ... 顺序收集已连接图像（忽略 None/空 tensor）。"""
        slots: List[Tuple[str, Any]] = []

        def _valid(tensor) -> bool:
            if tensor is None:
                return False
            if isinstance(tensor, torch.Tensor):
                try:
                    return tensor.numel() > 0
                except Exception:
                    return False
            return True

        def _sort_key(name: str) -> int:
            try:
                return int(str(name).rsplit("_", 1)[-1])
            except ValueError:
                digits = "".join(ch for ch in str(name) if ch.isdigit())
                return int(digits) if digits else 10_000

        collected: Dict[str, Any] = {}

        # Autogrow 主参数：dict[str, IMAGE]
        if isinstance(images, dict):
            for key, tensor in images.items():
                if _valid(tensor):
                    collected[str(key)] = tensor
        elif _valid(images):
            # 极端兼容：直接塞了单 tensor
            collected["image_0"] = images

        # 旧工作流：必填 image + image_2...
        if _valid(image):
            collected.setdefault("image_0", image)

        for key, tensor in extra_images.items():
            if not str(key).startswith("image"):
                continue
            if _valid(tensor):
                collected[str(key)] = tensor

        for name in sorted(collected.keys(), key=_sort_key):
            slots.append((name, collected[name]))

        return slots

    @classmethod
    def _expand_slot_to_frames(cls, image_tensor: torch.Tensor) -> List[torch.Tensor]:
        """
        将单个输入端口展开为帧列表。
        - 4D batch [N,H,W,C] 且 N>1：拆成 N 张 [1,H,W,C]
        - 其他：保持单张
        """
        if image_tensor is None:
            return []

        if not isinstance(image_tensor, torch.Tensor):
            raise TypeError(f"Unsupported image type: {type(image_tensor)}")

        if len(image_tensor.shape) == 4 and image_tensor.shape[0] > 1:
            return [image_tensor[i:i + 1] for i in range(image_tensor.shape[0])]

        # 统一成单帧 4D 张量。
        if len(image_tensor.shape) == 3:
            image_tensor = image_tensor.unsqueeze(0)
        return [image_tensor]

    @classmethod
    def _collect_frames(
        cls,
        images=None,
        image=None,
        **extra_images
    ) -> List[Tuple[str, torch.Tensor]]:
        """收集所有有效帧，返回 [(label, frame_tensor), ...]。"""
        frames: List[Tuple[str, torch.Tensor]] = []
        slots = cls._iter_image_slots(images=images, image=image, **extra_images)

        for slot_name, tensor in slots:
            slot_frames = cls._expand_slot_to_frames(tensor)
            if len(slot_frames) == 1:
                frames.append((slot_name, slot_frames[0]))
            else:
                for idx, frame in enumerate(slot_frames):
                    frames.append((f"{slot_name}[frame {idx + 1}]", frame))

        return frames

    @classmethod
    def _build_provider_config(
        cls,
        vlm_service: str,
        ollama_auto_unload: bool
    ) -> Tuple[str, dict, dict]:
        """解析服务配置，返回 (service_id, service, provider_config)。"""
        service_id, model_name = cls.parse_service_model(vlm_service)
        if not service_id:
            raise ValueError(f"Invalid service selection: {vlm_service}")

        from ..config_manager import config_manager
        service = config_manager.get_service(service_id)
        if not service:
            raise ValueError(f"Service config not found: {vlm_service}")

        vlm_models = service.get('vlm_models', [])
        target_model = None
        if model_name:
            target_model = next((m for m in vlm_models if m.get('name') == model_name), None)
            if not target_model:
                raise ValueError(f'视觉模型不存在：{vlm_service}，请重新选择，未改用其他模型')
        if not target_model:
            target_model = next(
                (m for m in vlm_models if m.get('is_default')),
                vlm_models[0] if vlm_models else None
            )
        if not target_model:
            raise ValueError(f"Service {vlm_service} has no available vision models")

        provider_config = {
            'provider': service_id,
            'model': target_model.get('name', ''),
            'base_url': service.get('base_url', ''),
            'api_key': service.get('api_key', ''),
            'temperature': target_model.get('temperature', 0.7),
            'max_tokens': target_model.get('max_tokens', 8192),
            'max_tokens_mode': target_model.get('max_tokens_mode', 'custom'),
            'thinking_levels': target_model.get('thinking_levels') or [],
            'thinking_style': target_model.get('thinking_style') or 'auto',
            'thinking_custom': target_model.get('thinking_custom') or {},
            'caption_mode': target_model.get('caption_mode', 'inherit'),
            'top_p': target_model.get('top_p', 0.9),
        }
        if service.get('type') == 'ollama':
            provider_config['auto_unload'] = ollama_auto_unload

        if not provider_config.get('model', ''):
            raise ValueError(f"Please configure model for {vlm_service}")
        if cls._service_requires_api_key(service) and not provider_config.get('api_key', ''):
            raise ValueError(f"Please configure API key and model for {vlm_service}")

        return service_id, service, provider_config

    @classmethod
    def _build_prompt(
        cls,
        rule: str,
        custom_rule: bool,
        custom_rule_content: str,
        user_prompt: str,
        multi_image_count: int = 1,
    ) -> Tuple[str, str]:
        """构建最终提示词，返回 (prompt_to_send, rule_name)。"""
        rule_name = "Custom Rule" if (custom_rule and custom_rule_content) else rule
        system_message = None

        if custom_rule and not (custom_rule_content or '').strip():
            raise ValueError('自定义规则已开启但内容为空，请填写规则或关闭自定义规则')
        if custom_rule and custom_rule_content:
            system_message = {"role": "system", "content": custom_rule_content}
        else:
            from ..config_manager import config_manager
            system_prompts = config_manager.get_system_prompts()
            vision_prompts = system_prompts.get('vision_prompts', {}) if system_prompts else {}

            template_found = False
            for key, value in vision_prompts.items():
                name = value.get('name', key)
                category = value.get('category', '')
                display_name = f"{category}/{name}" if category else name
                if display_name == rule or value.get('name') == rule or key == rule:
                    system_message = {
                        "role": value.get('role', 'system'),
                        "content": value.get('content', '')
                    }
                    template_found = True
                    break

            if not template_found or not system_message or not (system_message.get('content') or '').strip():
                if rule and (rule != '反推-自然语言' or any(
                        'node' in v.get('showIn', ['node']) for v in vision_prompts.values())):
                    raise ValueError(f'反推规则「{rule}」不存在或内容为空，请重新选择规则，未发送图片')
                if multi_image_count > 1:
                    system_message = {
                        "role": "system",
                        "content": "请详细描述这些图片的内容，并分析它们之间的关系和差异。"
                    }
                else:
                    system_message = {"role": "system", "content": "请详细描述这张图片的内容"}
                rule_name = "Default Rule"

        system_text = (
            system_message.get('content', '')
            if isinstance(system_message, dict)
            else str(system_message)
        )

        if multi_image_count > 1:
            system_text = (
                f"[重要提示：本次共提供了 {multi_image_count} 张图像，"
                f"请综合分析全部图像内容。]\n\n" + system_text
            )

        prompt_to_send = f"{system_text}\n\n{user_prompt}".strip() if user_prompt else system_text
        return prompt_to_send, rule_name

    # -------------------------------------------------------------------------
    # 每组帧只生成一份请求策略、一次计时和一条结果。
    @classmethod
    def _caption(cls, frames, prompt, label, service_id, service, config, request_id,
                 compress_mode, max_edge, quality, sizes, level):
        policy = CaptionPolicy.create(service, config, level, config.get('request_mode'))
        log_prepare(TASK_IMAGE_CAPTION, request_id, SOURCE_NODE, service.get('name', service_id),
                    format_model_with_thinking(config['model'], policy.level == THINKING_LEVEL_OFF), label)
        try:
            result = cls._run_vision_task(
                VisionService.caption_frames, service_id, frames=frames, prompt=prompt,
                config=config, service=service, request_id=request_id, source=SOURCE_NODE,
                compression=(compress_mode, max_edge, quality), sizes=sizes, policy=policy,
            )
        finally:
            policy.report(request_id)
        if not result or not result.get('success'):
            if result and result.get('error') == '任务被中断':
                raise InterruptProcessingException()
            raise RuntimeError((result or {}).get('error') or 'No result returned')
        return result['content'].strip()

    # -------------------------------------------------------------------------
    # execute（V3 主执行方法）
    # -------------------------------------------------------------------------

    @classmethod
    def execute(
        cls,
        images=None,
        multi_image_mode="Combined (One API Call)",
        rule=None,
        custom_rule=False,
        custom_rule_content="",
        user_prompt="",
        vlm_service=None,
        ollama_auto_unload=True,
        seed=None,
        compress_mode=None,
        compress_max_edge=None,
        compress_quality=None,
        thinking_level=None,
        image=None,
        request_mode=None,
        **extra_images
    ):
        unique_id = cls.hidden.unique_id
        request_id = None

        try:
            frames = cls._collect_frames(images=images, image=image, **extra_images)
            if not frames:
                raise ValueError(
                    "No image provided. Please connect at least one image to the image inputs."
                )

            service_id, service, provider_config = cls._build_provider_config(
                vlm_service, ollama_auto_unload
            )
            model_full_name = provider_config.get('model', '')
            provider_config['request_mode'] = request_mode
            max_images = get_model_max_images(model_full_name)

            mode_text = str(multi_image_mode or '')
            separate_mode = mode_text.startswith(('Separate', '分别')) or (
                'Separate' in mode_text and 'Combined' not in mode_text)
            multi_port = len(cls._iter_image_slots(images=images, image=image, **extra_images)) > 1
            use_combined = len(frames) > 1 and multi_port and not separate_mode
            original_count = len(frames)
            truncated_count = 0
            if use_combined and original_count > max_images:
                frames = frames[:max_images]
                truncated_count = original_count - max_images
                print(
                    f"{WARN_PREFIX} ⚠️ 图像数截断 | "
                    f"原始:{original_count} → 实际:{max_images} | "
                    f"已忽略:{truncated_count}张 | 模型:{model_full_name}"
                )

            prompt_to_send, rule_name = cls._build_prompt(
                rule=rule,
                custom_rule=bool(custom_rule),
                custom_rule_content=custom_rule_content or "",
                user_prompt=user_prompt or "",
                multi_image_count=len(frames) if use_combined else 1,
            )

            request_id = generate_request_id("vlm", None, unique_id)

            def _notify_truncated():
                if truncated_count <= 0:
                    return
                try:
                    from server import PromptServer
                    PromptServer.instance.send_sync("prompt_assistant.warning", {
                        "type": "image_truncated",
                        "model": model_full_name,
                        "max_images": max_images,
                        "original": original_count,
                        "truncated": truncated_count
                    })
                except Exception:
                    pass

            # 多动态端口 + Combined：一次 API 综合分析
            # 单端口 batch：始终逐帧（兼容旧行为）
            # Separate：始终逐图
            use_combined = use_combined and len(frames) > 1

            # 记录每张图实际发送尺寸（供第三个输出端口回传给下游换算坐标）
            sizes_out: List[Tuple[Any, Any, int, int]] = []

            groups = [[frame for _, frame in frames]] if use_combined else ([frame] for _, frame in frames)
            total = 1 if use_combined else len(frames)
            results = []
            _notify_truncated()
            for i, group in enumerate(groups):
                label = rule_name or 'Default Rule'
                frame_request_id = request_id
                if use_combined:
                    label += f' [Multi {len(group)}]'
                elif total > 1:
                    label += f' [{i + 1}/{total} · {frames[i][0]}]'
                    frame_request_id = generate_request_id('vlm', None, f'{unique_id}_f{i}')
                config = dict(provider_config)
                if service.get('type') == 'ollama':
                    config['auto_unload'] = bool(ollama_auto_unload) and i == total - 1
                results.append(cls._caption(
                    group, prompt_to_send, label, service_id, service, config, frame_request_id,
                    compress_mode, compress_max_edge, compress_quality, sizes_out, thinking_level,
                ))

            size_text = format_image_sizes(sizes_out)

            if len(results) == 1:
                return io.NodeOutput(results[0], results, size_text)

            combined_text = "\n---\n".join(results)
            return io.NodeOutput(combined_text, results, size_text)

        except InterruptProcessingException:
            raise
        except Exception as e:
            error_msg = format_api_error(e, vlm_service)
            log_error(TASK_IMAGE_CAPTION, request_id, error_msg, source=SOURCE_NODE)
            raise RuntimeError(f"Analysis error: {error_msg}")
