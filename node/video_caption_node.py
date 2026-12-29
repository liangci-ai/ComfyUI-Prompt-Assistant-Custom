"""
视频反推（视频理解）节点 - V3 版本

V3 迁移说明：
    - 继承 VLMNodeBase + io.ComfyNode
    - INPUT_TYPES → define_schema()
    - IS_CHANGED → fingerprint_inputs()
    - def analyze_video_content(self, ...) → @classmethod execute(cls, ...)

功能说明：
    - 同时支持 IMAGE batch（image_sequence）和 VIDEO 类型两个可选输入端口
    - 支持 Auto（均匀采样）和 Manual（手动索引）两种抽帧模式
    - 输出抽帧后的提示词文本和预览帧 IMAGE tensor
    - 保留对模型最大支持帧数的检测与截断逻辑
"""

import hashlib
from typing import List, Optional

import torch

from comfy.model_management import InterruptProcessingException
from comfy_api.latest import io

from ..services.vlm import VisionService
from ..utils.common import (
    format_api_error, format_model_with_thinking, generate_request_id,
    log_prepare, log_error, TASK_VIDEO_CAPTION, SOURCE_NODE,
    get_model_max_images, WARN_PREFIX
)
from ..services.thinking_control import (
    THINKING_LEVEL_DEFAULT,
    THINKING_LEVELS,
    service_thinking,
)
from .base import VLMNodeBase


class VideoCaptionNode(VLMNodeBase, io.ComfyNode):
    """视频反推节点（V3），支持视频/图像序列输入，自动/手动抽帧，输出提示词与预览帧"""

    @classmethod
    def define_schema(cls):
        service_options = cls.get_vlm_service_options()
        default_service = service_options[0] if service_options else "智谱"

        from ..config_manager import config_manager
        system_prompts = config_manager.get_system_prompts()

        video_prompts = {}
        active_video_id = None
        if system_prompts:
            video_prompts = system_prompts.get('video_prompts', {}) or {}
            active_video_id = system_prompts.get('active_prompts', {}).get('video')

        prompt_template_options = []
        id_to_display_name = {}
        for key, value in video_prompts.items():
            show_in = value.get('showIn', ["frontend", "node"])
            if 'node' not in show_in:
                continue
            name = value.get('name', key)
            category = value.get('category', '')
            display_name = f"{category}/{name}" if category else name
            id_to_display_name[key] = display_name
            prompt_template_options.append(display_name)

        default_template_name = prompt_template_options[0] if prompt_template_options else "视频-自然语言"
        if active_video_id and active_video_id in id_to_display_name:
            default_template_name = id_to_display_name[active_video_id]

        if not prompt_template_options:
            prompt_template_options = ["视频-自然语言"]

        return io.Schema(
            node_id="VideoCaptionNode",
            display_name="✨Video Caption (VLM)",
            category="✨Prompt Assistant",
            description="Extract text prompt from video frames using Vision-Language Models",
            inputs=[
                # IMAGE batch 输入（兼容大多数图像序列节点）
                io.Image.Input(
                    "video_frames",
                    tooltip=(
                        "视频帧序列（IMAGE batch，[帧数,H,W,C]），适合接图像序列类节点。"
                        "实际发送前按帧数自动压缩一次（如 4-6 帧最长边 768/质量 70），不改变预览帧分辨率"
                    ),
                    optional=True
                ),
                # VIDEO 类型输入（兼容 VHS 等专用视频节点）
                io.Video.Input(
                    "video",
                    tooltip=(
                        "VIDEO 类型输入端口，兼容 VHS 等视频节点；"
                        "与上面的视频帧端口同时连接时优先使用视频帧"
                    ),
                    optional=True
                ),
                io.Combo.Input(
                    "rule",
                    options=prompt_template_options,
                    default=default_template_name,
                    tooltip=(
                        "视频反推规则模板：在「提示词小助手设置 → 提示词优化和反推规则修改」里编辑，"
                        "模板里的系统提示词就是本次发给视觉模型的指令"
                    ),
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
                    tooltip="临时的自定义反推规则，只在「自定义规则」打开时生效"
                ),
                io.String.Input(
                    "user_prompt",
                    multiline=True,
                    default="",
                    tooltip="附加给模型的用户消息，会拼在规则模板的系统提示词之后；留空则只使用规则模板"
                ),
                # 抽帧模式：自动均匀 / 手动索引
                io.Combo.Input(
                    "sampling_mode",
                    options=["Auto (Uniform)", "Manual (Indices)"],
                    default="Auto (Uniform)",
                    tooltip=(
                        "抽帧方式。自动：在整段视频上均匀取帧；"
                        "手动：按下面「手动帧索引」指定的位置取帧"
                    ),
                ),
                io.Int.Input(
                    "frame_count",
                    default=5,
                    min=1,
                    max=32,
                    step=1,
                    tooltip="自动模式下要抽取的帧数（1~32）；帧越多越容易触达服务商的图片数量上限"
                ),
                io.String.Input(
                    "manual_indices",
                    default="",
                    tooltip=(
                        "手动模式下的帧序号，支持 0,10,20 这种逗号列表，也支持 0-10 这种范围写法；"
                        "自动模式下本项被忽略"
                    )
                ),
                io.Combo.Input(
                    "vlm_service",
                    options=service_options,
                    default=default_service,
                    tooltip=(
                        "本次视频反推使用的视觉模型服务。"
                        "服务商与模型在设置里的「API 管理器」配置"
                    )
                ),
                # 思考档位（前端会按当前所选模型自动裁剪可选项）
                io.Combo.Input(
                    "thinking_level",
                    options=THINKING_LEVELS,
                    default=THINKING_LEVEL_DEFAULT,
                    tooltip="「默认」不发送思考参数；「关闭」会尽量关闭思考。低 / 中 / 高 / 超高 / max / ultra 按模型的思考参数风格发送，部分档位可能映射到相同参数。可在「API 管理器 → 右键模型 → 修改模型参数设置」里勾选可用档位。",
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
                        "改变种子会让 ComfyUI 重新执行；种子不发送给模型，不保证相同回答。"
                    )
                ),
            ],
            outputs=[
                io.String.Output(
                    "caption_text",
                    tooltip="模型根据本次抽取的所有视频帧生成的描述文本"
                ),
                io.Image.Output(
                    "preview_frames",
                    tooltip="实际送去反推的那几帧图像，方便核对抽帧位置是否正确"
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
        video_frames=None, video=None, rule=None, custom_rule=None,
        custom_rule_content=None, user_prompt=None, sampling_mode=None,
        frame_count=None, manual_indices=None, vlm_service=None,
        ollama_auto_unload=None, seed=None, thinking_level=None
    ):
        temp_rule_hash = hashlib.md5((custom_rule_content or "").encode('utf-8')).hexdigest()
        user_hint_hash = hashlib.md5((user_prompt or "").encode('utf-8')).hexdigest()
        indices_hash = hashlib.md5((manual_indices or "").encode('utf-8')).hexdigest()

        # ComfyUI 的连线输入由上游签名负责，指纹阶段不提前解码整个 VIDEO。
        lazy_video = callable(getattr(video, 'get_components', None))
        frames = cls._resolve_input_tensor(video_frames, None if lazy_video else video)
        video_hash = id(video) if lazy_video else None
        if frames is not None:
            digest = hashlib.blake2b(digest_size=16)
            digest.update(str((tuple(frames.shape), frames.dtype)).encode())
            # 直接传入张量时涵盖所选帧的所有像素，不再只看三帧中心的红色通道。
            indices = cls._frame_indices(frames.shape[0], sampling_mode, frame_count, manual_indices)
            for idx in indices:
                digest.update(frames[idx].detach().cpu().contiguous().view(torch.uint8).numpy())
            video_hash = digest.digest()

        return hash((
            video_hash,
            rule,
            bool(custom_rule),
            temp_rule_hash,
            user_hint_hash,
            sampling_mode,
            frame_count,
            indices_hash,
            vlm_service,
            bool(ollama_auto_unload),
            seed,
            thinking_level,
            cls._model_fingerprint(vlm_service, 'vlm'),
            None if custom_rule and custom_rule_content else cls._rule_fingerprint('video', rule),
        ))

    # -------------------------------------------------------------------------
    # 内部辅助方法
    # -------------------------------------------------------------------------

    @classmethod
    def _resolve_input_tensor(
        cls,
        video_frames: Optional[torch.Tensor],
        video
    ) -> Optional[torch.Tensor]:
        """
        从两个输入端口（IMAGE batch 或 VIDEO 类型）解析出有效的帧张量。

        优先使用 video_frames，若为空则尝试从 video 中提取：
        - dict 类型（VHS 等）：查找 'frames' / 'video' 键
        - torch.Tensor：直接使用
        - 带有 frames/video 属性的对象
        """
        # 优先使用 IMAGE batch 端口
        if isinstance(video_frames, torch.Tensor) and video_frames.numel() > 0:
            return video_frames

        # 尝试从 VIDEO 端口提取
        if video is None:
            return None

        if isinstance(video, torch.Tensor):
            return video if video.numel() > 0 else None

        if isinstance(video, dict):
            # Tensor 不能用于布尔 or；不要误取容器内的音频/掩码张量。
            for key in ('frames', 'video', 'images', *video):
                tensor = video.get(key)
                if isinstance(tensor, torch.Tensor) and tensor.ndim == 4 and tensor.numel() > 0:
                    return tensor
            return None

        # 兼容具有 frames/video 属性的对象（兼容旧式 VHS 等节点）
        for attr in ('frames', 'video', 'images'):
            t = getattr(video, attr, None)
            if isinstance(t, torch.Tensor) and t.numel() > 0:
                return t

        # 原生 VideoInput 和相同接口的第三方视频：只解码一次，保留解码异常。
        if callable(getattr(video, 'get_components', None)):
            components = video.get_components()
            if isinstance(components, dict):
                return cls._resolve_input_tensor(None, components)
            tensor = getattr(components, 'images', None)
            if isinstance(tensor, torch.Tensor) and tensor.numel() > 0:
                return tensor

        # 尝试索引访问（少数特殊容器）
        try:
            first = video[0]
            if isinstance(first, (torch.Tensor, dict)):
                return cls._resolve_input_tensor(None, first)
        except Exception:
            pass

        return None

    @classmethod
    def _uniform_sample(cls, total: int, n: int) -> List[int]:
        """
        从 [0, total) 中均匀采样 n 个索引。
        算法：将序列分成 n 个等长区间，取每个区间中点。
        """
        if n >= total:
            return list(range(total))
        gap = total / n
        return [min(int(i * gap + gap / 2), total - 1) for i in range(n)]

    @classmethod
    def _parse_frame_indices(cls, indices_str: str, total_frames: int) -> List[int]:
        """
        解析手动帧索引字符串，支持单索引和范围格式。

        示例：
            "0,10,20"     → [0, 10, 20]
            "0-10,50,90"  → [0,1,...,10,50,90]
            "-1,-5"       → 倒数第 1 帧、倒数第 5 帧
        """
        indices = set()
        if not indices_str or not indices_str.strip():
            return []

        for part in indices_str.split(','):
            part = part.strip()
            if not part:
                continue
            try:
                if '-' in part.lstrip('-'):
                    # 检查是否是范围（排除负号）
                    # 寻找中间的 '-'（不含第一个字符的负号）
                    raw = part
                    # 先处理首位负号
                    prefix = ""
                    if raw.startswith('-'):
                        prefix = "-"
                        raw = raw[1:]
                    if '-' in raw:
                        left, right = raw.split('-', 1)
                        start = int(prefix + left) if left else 0
                        end = int(right)
                    else:
                        # 纯负数
                        indices.add(max(0, min((int(part) + total_frames), total_frames - 1)))
                        continue

                    # 处理负索引
                    if start < 0:
                        start += total_frames
                    if end < 0:
                        end += total_frames
                    start = max(0, min(start, total_frames - 1))
                    end = max(0, min(end, total_frames - 1))
                    if start <= end:
                        indices.update(range(start, end + 1))
                else:
                    idx = int(part)
                    if idx < 0:
                        idx += total_frames
                    indices.add(max(0, min(idx, total_frames - 1)))
            except ValueError:
                print(f"{WARN_PREFIX} 忽略无效的帧索引格式: {part}")

        return sorted(list(indices))

    @classmethod
    def _frame_indices(cls, total, sampling_mode, frame_count, manual_indices):
        """仅计算索引，等确定模型上限后再复制所需的帧。"""
        if sampling_mode == "Manual (Indices)":
            selected = cls._parse_frame_indices(manual_indices, total)
            if not selected:
                print(f"{WARN_PREFIX} 手动帧索引无效或为空，回退到均匀采样 8 帧")
                selected = cls._uniform_sample(total, min(8, total))
            return selected
        return cls._uniform_sample(total, max(1, min(frame_count or 5, total)))

    # -------------------------------------------------------------------------
    # execute（V3 主执行方法）
    # -------------------------------------------------------------------------

    @classmethod
    def execute(
        cls,
        video_frames=None, video=None,
        rule=None, custom_rule=None, custom_rule_content=None,
        user_prompt=None, sampling_mode=None, frame_count=None,
        manual_indices=None, vlm_service=None,
        ollama_auto_unload=None, seed=None, thinking_level=None
    ):
        unique_id = cls.hidden.unique_id
        request_id = None

        try:
            # ------------------------------------------------------------------
            # 1. 解析有效帧张量
            # ------------------------------------------------------------------
            input_tensor = cls._resolve_input_tensor(video_frames, video)
            if input_tensor is None or input_tensor.numel() == 0:
                raise ValueError(
                    "No video frames provided. "
                    "Please connect an IMAGE batch or VIDEO input."
                )

            # ------------------------------------------------------------------
            # 2. 抽帧（根据模式）
            # ------------------------------------------------------------------
            if input_tensor.ndim != 4 or input_tensor.shape[-1] not in (1, 3, 4):
                raise ValueError(f"Expected video frames [N,H,W,C], got {tuple(input_tensor.shape)}")
            selected = cls._frame_indices(input_tensor.shape[0], sampling_mode, frame_count, manual_indices)

            # ------------------------------------------------------------------
            # 3. 构建提示词
            # ------------------------------------------------------------------
            rule_name = "Custom Rule" if (custom_rule and custom_rule_content) else rule
            system_message = None

            if custom_rule and custom_rule_content:
                system_message = {"role": "system", "content": custom_rule_content}
            else:
                from ..config_manager import config_manager
                system_prompts = config_manager.get_system_prompts()
                video_prompts = system_prompts.get('video_prompts', {}) if system_prompts else {}

                entry = cls._rule_entry(video_prompts or {}, rule)
                if entry.get('content'):
                    system_message = {"role": entry.get('role', 'system'), "content": entry['content']}
                else:
                    system_message = {"role": "system", "content": "请详细描述这段视频的内容"}
                    rule_name = "Default Rule"

            # ------------------------------------------------------------------
            # 4. 解析服务与模型
            # ------------------------------------------------------------------
            service_id, model_name = cls.parse_service_model(vlm_service)
            if not service_id:
                raise ValueError(f"Invalid service selection: {vlm_service}")

            from ..config_manager import config_manager
            service = config_manager.get_service(service_id)
            if not service:
                raise ValueError(f"Service config not found: {vlm_service}")

            target_model = cls._selected_model(service, 'vlm', model_name)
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

            # ------------------------------------------------------------------
            # 5. 模型最大帧数截断检查（保留此机制）
            # ------------------------------------------------------------------
            model_full_name = provider_config.get('model')
            max_images = get_model_max_images(model_full_name)

            original_count = len(selected)
            truncated_count = 0
            if original_count > max_images:
                # 与旧工作流一致，按时间顺序保留最前面的若干个已选索引。
                selected = selected[:max_images]
                truncated_count = original_count - max_images
                print(
                    f"{WARN_PREFIX} ⚠️ 帧数截断 | "
                    f"原始:{original_count} → 实际:{max_images} | "
                    f"已忽略:{truncated_count}帧 | 模型:{model_full_name}"
                )

            # 预览与实际请求使用同一批帧，交给服务层 prepare_images_for_api 一次编码。
            preview_tensor = input_tensor[selected]
            frames_data = list(preview_tensor.unbind(0))

            # 注入帧数元信息，帮助模型逐帧分析
            actual_frame_count = len(frames_data)
            system_text = (
                system_message.get('content', '')
                if isinstance(system_message, dict)
                else str(system_message)
            )
            frame_info_prefix = (
                f"[重要提示：本次共提供了 {actual_frame_count} 帧图像，"
                f"请务必逐帧分析，确保输出的描述数量与帧数一致。]\n\n"
            )
            system_text = frame_info_prefix + system_text
            prompt_to_send = f"{system_text}\n\n{user_prompt}".strip() if user_prompt else system_text

            # ------------------------------------------------------------------
            # 6. 准备日志与 API 调用
            # ------------------------------------------------------------------
            request_id = generate_request_id("video", None, unique_id)

            thinking_disabled, _ = service_thinking(service, model_full_name, 'vlm', thinking_level)
            model_display = format_model_with_thinking(model_full_name, thinking_disabled)
            service_display_name = service.get('name', service_id)

            log_prepare(
                TASK_VIDEO_CAPTION, request_id, SOURCE_NODE,
                service_display_name, model_display, rule_name,
                {"抽帧模式": sampling_mode, "帧数": len(frames_data)}
            )

            if not provider_config.get('model', ''):
                raise ValueError(f"Please configure model for {vlm_service}")
            if cls._service_requires_api_key(service) and not provider_config.get('api_key', ''):
                raise ValueError(f"Please configure API key and model for {vlm_service}")

            result = cls._run_vision_task(
                VisionService.analyze_images,
                service_id,
                images_data=frames_data,
                prompt_content=prompt_to_send,
                request_id=request_id,
                custom_provider=service_id,
                custom_provider_config=provider_config,
                task_type=TASK_VIDEO_CAPTION,
                source=SOURCE_NODE,
                thinking_level=thinking_level
            )

            # ------------------------------------------------------------------
            # 7. 处理返回结果
            # ------------------------------------------------------------------
            if result and result.get('success'):
                # 成功后推送截断警告到前端
                if truncated_count > 0:
                    try:
                        from server import PromptServer
                        PromptServer.instance.send_sync("prompt_assistant.warning", {
                            "type": "frame_truncated",
                            "model": model_full_name,
                            "max_images": max_images,
                            "original": original_count,
                            "truncated": truncated_count
                        })
                    except Exception:
                        pass

                data = result.get('data', {})
                caption_text = data.get('description', data.get('caption', '')).strip()
                if not caption_text:
                    error_msg = 'API returned empty result'
                    log_error(TASK_VIDEO_CAPTION, request_id, error_msg, source=SOURCE_NODE)
                    raise RuntimeError(f"Analysis failed: {error_msg}")

                return io.NodeOutput(caption_text, preview_tensor)
            else:
                error_msg = (
                    result.get('error', 'Unknown error') if result
                    else 'No result returned'
                )
                if error_msg == "任务被中断":
                    raise InterruptProcessingException()
                log_error(TASK_VIDEO_CAPTION, request_id, error_msg, source=SOURCE_NODE)
                raise RuntimeError(f"Analysis failed: {error_msg}")

        except InterruptProcessingException:
            raise
        except Exception as e:
            error_msg = format_api_error(e, vlm_service)
            log_error(TASK_VIDEO_CAPTION, request_id, error_msg, source=SOURCE_NODE)
            raise RuntimeError(f"Analysis error: {error_msg}")
