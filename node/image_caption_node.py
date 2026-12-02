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
    - 多图默认一次 API 调用（analyze_images）；可选逐图独立调用
    - 支持 IMAGE batch 输入：逐帧独立调用 VLM，输出合并文本 + 字符串列表
    - 两个输出端口：
        · caption_text  (STRING)      - 所有结果用 "\\n---\\n" 合并的完整文本
        · caption_list  (STRING List) - 每张/每帧独立结果的字符串列表（is_output_list=True）
"""

from typing import Any, Dict, List, Optional, Tuple

import torch
from comfy.model_management import InterruptProcessingException
from comfy_api.latest import io

from ..services.vlm import VisionService
from ..utils.common import (
    format_api_error, format_model_with_thinking, generate_request_id,
    get_model_max_images, log_prepare, log_error, TASK_IMAGE_CAPTION, SOURCE_NODE,
    WARN_PREFIX,
    COMPRESS_MODES, COMPRESS_MODE_AUTO, format_image_sizes,
)
from ..services.thinking_control import (
    THINKING_LEVEL_DEFAULT,
    THINKING_LEVELS,
    build_thinking_suppression,
    resolve_thinking_params,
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
            active_vision_id = system_prompts.get('active_prompts', {}).get('vision')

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
                        "分别：每张图像单独反推。"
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
                        "关闭：原样发送原图（长边超过 4096px 或总量过大时会自动强制压缩一次）；"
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
                        "服务商与模型在设置里的「API 管理器」配置，也可以在反推按钮上右键切换"
                    )
                ),
                # 思考档位（前端会按当前所选模型自动裁剪可选项）
                io.Combo.Input(
                    "thinking_level",
                    options=THINKING_LEVELS,
                    default=THINKING_LEVEL_DEFAULT,
                    tooltip=(
                        "控制本次调用是否开启模型思考以及思考强度。"
                        "默认（跟随服务设置）= 沿用服务级「关闭思维链」开关；"
                        "低/中/高/超高 会按该模型在 API 管理器里设置的「思考参数风格」"
                        "翻译成 reasoning_effort、thinking.budget_tokens、thinkingConfig 等参数。"
                        "某个模型能用哪几档由你自己在「API 管理器 → 右键模型 → 修改模型参数设置」"
                        "里勾选；不勾则全部可选"
                    )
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
                        "反推本身是确定性的，这个值只用于判断是否重跑："
                        "改成非固定值（randomize 等）会强制重新执行"
                    )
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
                    tooltip="每张图各自的反推结果列表，单张时是只有一个元素的列表"
                ),
                # 本次实际发送给 AI 的图像尺寸（便于把 AI 给的坐标换算回原图）
                io.String.Output(
                    "image_size",
                    tooltip=(
                        "本次实际发送给 AI 的图像尺寸，例如 1536x2304→683x1024（缩放 0.445x）；"
                        "多图用分号分隔。AI 返回的坐标属于这个尺寸，乘回缩放比才是原图像素"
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

        return hash((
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
            collected.setdefault("image", image)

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

        # 统一成 4D，便于后续 _image_to_base64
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
            'max_tokens': target_model.get('max_tokens', 1000),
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

            if not template_found or not system_message or not system_message.get('content'):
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
    # 内部辅助：分析单张图像
    # -------------------------------------------------------------------------

    @classmethod
    def _analyze_single_image(
        cls,
        image_data: str,
        prompt_to_send: str,
        rule_name: str,
        service_id: str,
        service: dict,
        provider_config: dict,
        request_id: str,
        frame_index=None,
        frame_label: Optional[str] = None,
        compress_mode=None,
        compress_max_edge=None,
        compress_quality=None,
        sizes_out: Optional[list] = None,
        thinking_level=None,
    ) -> str:
        """
        对单张图像调用 VLM 进行分析，返回文本结果。
        """
        if frame_label:
            label = f" [{frame_label}]"
        elif frame_index is not None:
            label = f" [Frame {frame_index + 1}]"
        else:
            label = ""

        model_full_name = provider_config.get('model')
        disable_thinking_enabled = service.get('disable_thinking', True)
        thinking_extra = resolve_thinking_params(
            service_id, model_full_name,
            disable_thinking=disable_thinking_enabled,
            level=thinking_level,
        )
        model_display = format_model_with_thinking(model_full_name, bool(thinking_extra))
        service_display_name = service.get('name', service_id)

        log_prepare(
            TASK_IMAGE_CAPTION, request_id, SOURCE_NODE,
            service_display_name, model_display, rule_name + label
        )

        result = cls._run_vision_task(
            VisionService.analyze_image,
            service_id,
            image_data=image_data,
            prompt_content=prompt_to_send,
            request_id=request_id,
            custom_provider=service_id,
            custom_provider_config=provider_config,
            source=SOURCE_NODE,
            compress_mode=compress_mode,
            compress_max_edge=compress_max_edge,
            compress_quality=compress_quality,
            sizes_out=sizes_out,
            thinking_level=thinking_level,
        )

        if result and result.get('success'):
            data = result.get('data', {})
            # V3 重构后返回键名为 description，兼容旧版 caption
            caption_text = data.get('description', data.get('caption', '')).strip()
            if not caption_text:
                error_msg = 'API returned empty result'
                log_error(TASK_IMAGE_CAPTION, request_id, error_msg, source=SOURCE_NODE)
                raise RuntimeError(f"Analysis failed: {error_msg}")
            return caption_text
        else:
            error_msg = (
                result.get('error', 'Unknown error') if result
                else 'No result returned'
            )
            if error_msg == "任务被中断":
                raise InterruptProcessingException()
            log_error(TASK_IMAGE_CAPTION, request_id, error_msg, source=SOURCE_NODE)
            raise RuntimeError(f"Analysis failed: {error_msg}")

    @classmethod
    def _analyze_multi_images(
        cls,
        images_data: List[str],
        prompt_to_send: str,
        rule_name: str,
        service_id: str,
        service: dict,
        provider_config: dict,
        request_id: str,
        compress_mode=None,
        compress_max_edge=None,
        compress_quality=None,
        sizes_out: Optional[list] = None,
        thinking_level=None,
    ) -> str:
        """一次 API 调用分析多张图像。"""
        model_full_name = provider_config.get('model')
        disable_thinking_enabled = service.get('disable_thinking', True)
        thinking_extra = resolve_thinking_params(
            service_id, model_full_name,
            disable_thinking=disable_thinking_enabled,
            level=thinking_level,
        )
        model_display = format_model_with_thinking(model_full_name, bool(thinking_extra))
        service_display_name = service.get('name', service_id)

        log_prepare(
            TASK_IMAGE_CAPTION, request_id, SOURCE_NODE,
            service_display_name, model_display,
            f"{rule_name} [Multi {len(images_data)}]"
        )

        result = cls._run_vision_task(
            VisionService.analyze_images,
            service_id,
            images_data=images_data,
            prompt_content=prompt_to_send,
            request_id=request_id,
            custom_provider=service_id,
            custom_provider_config=provider_config,
            source=SOURCE_NODE,
            task_type=TASK_IMAGE_CAPTION,
            compress_mode=compress_mode,
            compress_max_edge=compress_max_edge,
            compress_quality=compress_quality,
            sizes_out=sizes_out,
            thinking_level=thinking_level,
        )

        if result and result.get('success'):
            data = result.get('data', {})
            caption_text = data.get('description', data.get('caption', '')).strip()
            if not caption_text:
                error_msg = 'API returned empty result'
                log_error(TASK_IMAGE_CAPTION, request_id, error_msg, source=SOURCE_NODE)
                raise RuntimeError(f"Analysis failed: {error_msg}")
            return caption_text

        error_msg = (
            result.get('error', 'Unknown error') if result
            else 'No result returned'
        )
        if error_msg == "任务被中断":
            raise InterruptProcessingException()
        log_error(TASK_IMAGE_CAPTION, request_id, error_msg, source=SOURCE_NODE)
        raise RuntimeError(f"Analysis failed: {error_msg}")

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
            max_images = get_model_max_images(model_full_name)

            original_count = len(frames)
            truncated_count = 0
            if original_count > max_images:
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
                multi_image_count=len(frames),
            )

            request_id = generate_request_id("vlm", None, unique_id)
            mode_text = str(multi_image_mode or "")
            separate_mode = (
                mode_text.startswith("Separate")
                or mode_text.startswith("分别")
                or ("Separate" in mode_text and "Combined" not in mode_text)
            )
            multi_port = len(cls._iter_image_slots(images=images, image=image, **extra_images)) > 1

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
            use_combined = len(frames) > 1 and multi_port and not separate_mode

            # 记录每张图实际发送尺寸（供第三个输出端口回传给下游换算坐标）
            sizes_out: List[Tuple[Any, Any, int, int]] = []

            if use_combined:
                images_data = [cls._image_to_base64(frame) for _, frame in frames]
                description = cls._analyze_multi_images(
                    images_data=images_data,
                    prompt_to_send=prompt_to_send,
                    rule_name=rule_name,
                    service_id=service_id,
                    service=service,
                    provider_config=provider_config,
                    request_id=request_id,
                    compress_mode=compress_mode,
                    compress_max_edge=compress_max_edge,
                    compress_quality=compress_quality,
                    sizes_out=sizes_out,
                    thinking_level=thinking_level,
                )
                _notify_truncated()
                return io.NodeOutput(description, [description], format_image_sizes(sizes_out))

            single_prompt, _ = cls._build_prompt(
                rule=rule,
                custom_rule=bool(custom_rule),
                custom_rule_content=custom_rule_content or "",
                user_prompt=user_prompt or "",
                multi_image_count=1,
            )

            results: List[str] = []
            total = len(frames)
            for i, (label, frame) in enumerate(frames):
                image_data = cls._image_to_base64(frame)
                frame_provider_config = provider_config
                if service.get('type') == 'ollama':
                    frame_provider_config = provider_config.copy()
                    frame_provider_config['auto_unload'] = bool(ollama_auto_unload) and i == total - 1

                frame_request_id = (
                    request_id if total == 1
                    else generate_request_id("vlm", None, f"{unique_id}_f{i}")
                )
                description = cls._analyze_single_image(
                    image_data=image_data,
                    prompt_to_send=single_prompt if total > 1 else prompt_to_send,
                    rule_name=rule_name,
                    service_id=service_id,
                    service=service,
                    provider_config=frame_provider_config,
                    request_id=frame_request_id,
                    frame_index=i if total > 1 else None,
                    frame_label=label if total > 1 else None,
                    compress_mode=compress_mode,
                    compress_max_edge=compress_max_edge,
                    compress_quality=compress_quality,
                    sizes_out=sizes_out,
                    thinking_level=thinking_level,
                )
                results.append(description)

            _notify_truncated()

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
