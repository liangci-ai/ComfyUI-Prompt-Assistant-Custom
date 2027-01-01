"""
OpenAI兼容服务基类
为LLM和VLM服务提供统一的OpenAI兼容API处理逻辑
"""

import json
import os
import time
import asyncio
import httpx
from typing import Optional, Dict, Any, List, Callable
from urllib.parse import urlsplit
from .core import BaseAPIService, HTTPClientPool, notify_parameter_fallback
from .network_errors import network_error, safe_detail
from .ollama_utils import wait_before_ollama_unload
from ..utils.common import (
    format_api_error, ProgressBar, log_complete, log_error,
    PREFIX, PROCESS_PREFIX, WARN_PREFIX, ERROR_PREFIX, format_elapsed_time,
    TASK_IMAGE_CAPTION, TASK_VIDEO_CAPTION
)
from .thinking_control import build_thinking_suppression


# ---------------------------------------------------------------------------
# ComfyUI 设置 → 最大输出 Token
#
# 「最大Token数」既可以在 API 管理器里按模型单独设，也可以在 ComfyUI 设置弹窗的
# 提示词小助手分组里设一个全局值（PromptAssistant.Settings.VisionMaxTokens）。
# 模型明确选择跟随服务商时省略可选上限；自定义模式沿用全局值 > 模型值 > 兜底。
# 这里不再对上限做任何硬钳制（旧版本视觉分支曾 min(max_tokens, 1500)）。
# ---------------------------------------------------------------------------
_COMFY_SETTINGS_CACHE: Dict[str, Any] = {"path": None, "mtime": 0.0, "data": {}}

SETTING_VISION_MAX_TOKENS = "PromptAssistant.Settings.VisionMaxTokens"
SETTING_ALWAYS_SEND_MAX_TOKENS = "PromptAssistant.Settings.AlwaysSendMaxTokens"

# 两边都没有配置时的兜底值（原先视觉分支是 1500，太短，反推长描述必被截断）
DEFAULT_MAX_TOKENS = 8192


def _comfy_user_settings() -> Dict[str, Any]:
    """读取 user/default/comfy.settings.json，按 mtime 缓存，读不到就当空。"""
    try:
        import folder_paths
        path = os.path.join(folder_paths.get_user_directory(), "default", "comfy.settings.json")
    except Exception:
        return {}
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {}
    if _COMFY_SETTINGS_CACHE["path"] == path and _COMFY_SETTINGS_CACHE["mtime"] == mtime:
        return _COMFY_SETTINGS_CACHE["data"]
    data: Dict[str, Any] = {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            loaded = json.load(handle)
        if isinstance(loaded, dict):
            data = loaded
    except Exception:
        data = {}
    _COMFY_SETTINGS_CACHE.update({"path": path, "mtime": mtime, "data": data})
    return data


def _setting_int(key: str, default: int = 0) -> int:
    value = _comfy_user_settings().get(key, default)
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return default
    return number


def _setting_bool(key: str, default: bool = False) -> bool:
    value = _comfy_user_settings().get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return default


def http_options(service):
    """All five text/vision entry points must use the same wire protocol."""
    service = service or {}
    kind = service.get('type')
    if kind == 'responses':
        return {'protocol': kind, 'responses_stream': service.get('responses_stream') is not False}
    return {'protocol': kind if kind in ('anthropic', 'gemini') else 'openai'}


def model_token_limit(service, kind, model, configured):
    """None means omit the wire field, not 'supply a fallback'. Keep LLM/VLM lists separate."""
    service = service or {}
    entry = next((m for m in service.get(kind + '_models') or [] if m.get('name') == model), {})
    if service.get('type') != 'anthropic' and entry.get('max_tokens_mode') == 'provider':
        return None
    return configured if configured is not None else 0


def resolve_max_tokens(model_max_tokens: Any, is_vision_task: bool) -> int:
    """决定本次请求真正发送的 max_tokens（不再有硬上限）。"""
    # 1) 设置弹窗里的全局值优先
    global_limit = _setting_int(SETTING_VISION_MAX_TOKENS, 0)
    if global_limit > 0:
        return global_limit
    # 2) 模型自己的配置
    try:
        configured = int(model_max_tokens)
    except (TypeError, ValueError):
        configured = 0
    if configured > 0:
        return configured
    # 3) 兜底
    return DEFAULT_MAX_TOKENS if is_vision_task else 4096


def always_send_max_tokens() -> bool:
    """未开启「高级参数」时是否也发送 max_tokens。"""
    # 默认开启：不显式传 max_tokens 时，不少服务商只会给 2048/4096，长内容会被悄悄截断
    return _setting_bool(SETTING_ALWAYS_SEND_MAX_TOKENS, True)


def optional_output_limit(configured, vision, send_limit):
    """For standard requests with optional limits. An explicit provider choice wins."""
    if configured is None:
        return None
    if send_limit or always_send_max_tokens() or _setting_int(SETTING_VISION_MAX_TOKENS) > 0:
        return resolve_max_tokens(configured, vision)
    return None


class OpenAICompatibleService(BaseAPIService):
    """
    OpenAI兼容API服务基类
    处理所有OpenAI格式的API请求（智谱、硅基流动、302.ai、Ollama等）
    """
    
    # ---已知的API端点路径（用于智能检测）---
    _known_endpoints = ['/chat/completions', '/v1/messages', '/completions']
    
    @staticmethod
    def parse_api_url(raw_url: str) -> str:
        """
        智能解析 base_url，生成最终请求地址
        
        规则：
        1. '#' 结尾 → 强制使用完整地址（移除#）
        2. 已包含已知端点路径 → 直接使用，不再拼接
        3. 其他 → 正常拼接 /chat/completions
        
        参数:
            raw_url: 用户输入的原始URL
            
        返回:
            str: 最终请求地址
        """
        if not raw_url:
            return ''
        
        url = raw_url.strip()
        
        # 规则1：井号强制模式 - 用户明确要求使用完整地址
        if url.endswith('#'):
            return url[:-1].rstrip('/')
        
        # 规则2：智能检测 - 检查URL中是否已包含已知的API端点
        for endpoint in OpenAICompatibleService._known_endpoints:
            if endpoint in url:
                # 已包含完整端点，直接返回（移除末尾斜杠）
                return url.rstrip('/')
        
        parts = urlsplit(url.rstrip('/'))
        if parts.hostname == 'api.openai.com' and not parts.path:
            url = url.rstrip('/') + '/v1'
        
        # 规则3：常规模式 - 需要拼接 /chat/completions
        return url.rstrip('/') + '/chat/completions'
    
    # _provider_base_urls 和 _provider_display_names 已移除，相关逻辑改由 config_manager 统一管理
    
    @staticmethod
    def _filter_payload(payload: Dict[str, Any], level: int) -> Dict[str, Any]:
        """
        根据重试级别清洗请求体 (简化的三级降级策略)
        
        Level 0: 完整请求 (按用户设置发送)
        Level 1: 移除思维链参数 (thinking, enable_thinking, reasoning_effort, 等)
        Level 2: 去除采样等可选字段，保留用户已发送的输出上限
        """
        if level <= 0:
            return payload.copy()
            
        filtered = payload.copy()
        
        # Level 1: 移除思维链参数 + response_format
        # 注：response_format 在 Zhipu GLM-4V 等严格服务商上会触发 400，Level-1 同步移除
        thinking_keys = [
            "thinking", "enable_thinking", "reasoning_effort", 
            "reasoning", "thinking_level", "think", "thinking_budget", "output_config", "thinkingConfig",
            "response_format",  # BUG-02 修复：Level-1 一并移除，防止部分服务商拒绝该字段
        ]
        for k in thinking_keys:
            filtered.pop(k, None)
            
        if level >= 2:
            # Never silently turn a capped request into an uncapped retry.
            core_keys = ["model", "messages", "stream", "max_tokens", "max_completion_tokens"]
            filtered = {k: filtered[k] for k in core_keys if k in filtered}
            
        return filtered

    @staticmethod
    def _merge_system_prompts(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        合并多条System Message为单一条目
        并将System Message置于列表首位
        解决部分服务商不支持多条System Message的问题
        """
        system_contents = []
        other_messages = []
        
        for msg in messages:
            if msg.get('role') == 'system':
                content = msg.get('content', '')
                if content:
                    system_contents.append(content)
            else:
                other_messages.append(msg)
        
        if not system_contents:
            return messages
            
        # 合并内容
        merged_system = "\n\n".join(system_contents)
        
        # 构建新列表：System在首位 + 其他消息
        return [{"role": "system", "content": merged_system}] + other_messages

    @classmethod
    async def _http_request_chat_completions(
        cls,
        base_url: str,
        api_key: str,
        model: str,
        messages: List[Dict[str, Any]],
        temperature: float = 0.7,
        top_p: float = 0.9,
        max_tokens: Optional[int] = 2000,
        thinking_extra: Optional[Dict[str, Any]] = None,
        enable_advanced_params: bool = False,
        stream_callback: Optional[Callable[[str], None]] = None,
        request_id: Optional[str] = None,
        provider_display_name: str = "未知服务",
        cancel_event: Optional[Any] = None,
        task_type: str = None,
        source: str = None,
        filter_thinking_output: bool = True,
        protocol: str = 'openai',
        caption_policy=None,
        ollama_compatible=False,
        ollama_unload: bool = True,
        responses_stream: bool = True,
    ) -> Dict[str, Any]:
        """
        使用HTTP直连调用/chat/completions接口
        统一处理所有OpenAI兼容的服务商 (支持三级降级重试)
        
        参数:
            enable_advanced_params: 是否发送高级参数(temperature/top_p/max_tokens)
            protocol: 请求协议。'openai' = OpenAI /chat/completions（默认）；
                      'responses' = OpenAI /v1/responses；
                      'anthropic' = Anthropic Messages /v1/messages；
                      'gemini' = Google Gemini 原生 /v1beta/models/{model}:streamGenerateContent。
                      仅影响"URL / 请求头 / 请求体 / 流式解析"这四处，
                      重试、进度条、中断、超时等管线各协议完全共用。
        """
        from ..server import is_streaming_progress_enabled
        
        # 是否走 Anthropic Messages 协议
        is_anthropic = (protocol or 'openai').lower() == 'anthropic'
        if is_anthropic:
            from . import anthropic_protocol

        # 是否走 Google Gemini 原生协议
        is_gemini = (protocol or 'openai').lower() == 'gemini'
        if is_gemini:
            from . import gemini_protocol
        is_responses = protocol == 'responses'
        if is_responses:
            from . import responses_protocol
        
        try:
            # 清理输入参数
            base_url = cls._sanitize_config_str(base_url)
            api_key = cls._sanitize_config_str(api_key)
            
            # 构建请求URL
            if is_responses:
                url = responses_protocol.parse_api_url(base_url)
            elif is_anthropic:
                url = anthropic_protocol.parse_api_url(base_url)
            elif is_gemini:
                # Gemini 的地址里必须带模型名，所以这里要传 model
                url = gemini_protocol.parse_api_url(base_url, model)
            else:
                if urlsplit(base_url).path.rstrip('/').endswith('/responses'):
                    return {'success': False, 'error': '此地址使用 /responses，请在 API 管理器中选择 OpenAI Responses 协议。'}
                url = cls.parse_api_url(base_url)
            
            # 预处理：合并System Prompts (Level 0 默认应用)
            merged_messages = cls._merge_system_prompts(messages)
            
            # 构建基础请求体 (仅必选参数)
            initial_payload = {
                "model": model,
                "messages": merged_messages,
                "stream": True
            }
            
            # 旧版视觉任务默认带上限，除非模型明确选择跟随服务商。
            is_vision_task = task_type in [TASK_IMAGE_CAPTION, TASK_VIDEO_CAPTION] if task_type else False

            if caption_policy:
                resolved_max_tokens = caption_policy.limit
            elif is_anthropic:
                resolved_max_tokens = resolve_max_tokens(max_tokens, is_vision_task)
            else:
                budget = ((thinking_extra or {}).get('thinking') or {}).get('budget_tokens')
                resolved_max_tokens = optional_output_limit(
                    max_tokens, is_vision_task, enable_advanced_params or is_vision_task or is_gemini or bool(budget))

            # 开启「高级参数」或视觉任务时发送采样参数；另外允许用设置项让普通请求也总是带上
            # max_tokens（部分服务商默认值很小，不显式传就会被提前截断）。
            if caption_policy:
                if caption_policy.mode != 'standard':
                    initial_payload.pop('stream')  # Chat Completions 默认为 JSON
                if caption_policy.advanced:
                    initial_payload.update(temperature=temperature, top_p=top_p)
            elif enable_advanced_params or is_vision_task:
                initial_payload["temperature"] = temperature
                initial_payload["top_p"] = top_p
            if resolved_max_tokens is not None:
                initial_payload["max_tokens"] = resolved_max_tokens

            # 添加思维链控制参数
            if thinking_extra:
                initial_payload.update(thinking_extra)
            
            # Anthropic 协议：整体改用 Messages 请求体
            # （不透传 thinking_extra —— 那些是 OpenAI 生态方言，Anthropic 会因未知字段 400）
            if is_anthropic:
                initial_payload = anthropic_protocol.build_payload(
                    model=model,
                    messages=merged_messages,
                    temperature=temperature,
                    top_p=top_p,
                    max_tokens=resolved_max_tokens,
                    enable_advanced_params=enable_advanced_params,
                    is_vision_task=is_vision_task and not caption_policy,
                )
                # Messages only accepts its own thinking dialect, on every node type.
                thinking = (thinking_extra or {}).get('thinking') or {}
                if thinking.get('type') in ('enabled', 'adaptive', 'disabled'):
                    initial_payload['thinking'] = thinking
                if (thinking_extra or {}).get('output_config'):
                    initial_payload['output_config'] = thinking_extra['output_config']

            # Budget-based gateways also require room for the final answer.
            thinking = initial_payload.get('thinking') or {}
            limit = initial_payload.get('max_tokens')
            if thinking.get('budget_tokens') and limit is not None and thinking['budget_tokens'] >= limit:
                return {'success': False, 'error': f"思考预算 {thinking['budget_tokens']} 必须小于最大 Token 数 {limit}，请提高上限或降低思考档位"}
            if thinking.get('budget_tokens') or thinking.get('type') == 'adaptive':
                initial_payload.pop('temperature', None)
                initial_payload.pop('top_p', None)

            # Responses 和 Gemini 使用各自的请求结构，不透传 Chat 字段。
            if is_responses:
                initial_payload = responses_protocol.build_payload(
                    model=model, messages=merged_messages, temperature=temperature, top_p=top_p,
                    max_tokens=resolved_max_tokens, thinking=thinking_extra or {},
                    enable_advanced_params=enable_advanced_params,
                    stream=caption_policy.mode == 'standard' if caption_policy else responses_stream,
                    minimal=bool(caption_policy and caption_policy.mode == 'minimal'))
            elif is_gemini:
                initial_payload = gemini_protocol.build_payload(
                    model=model,
                    messages=merged_messages,
                    temperature=temperature,
                    top_p=top_p,
                    max_tokens=resolved_max_tokens,
                    enable_advanced_params=enable_advanced_params,
                    is_vision_task=is_vision_task and not caption_policy,
                    thinking=thinking_extra,
                )
            elif not is_anthropic and 'max_tokens' in initial_payload and urlsplit(url).hostname == 'api.openai.com':
                # Official Chat Completions: o-series rejects the legacy field. Other gateways keep their dialect.
                initial_payload['max_completion_tokens'] = initial_payload.pop('max_tokens')
            
            # 构建请求头
            headers = {"Content-Type": "application/json"}
            if api_key and api_key.strip():
                headers["Authorization"] = f"Bearer {api_key}"
            
            # Anthropic 协议：x-api-key + anthropic-version
            if is_anthropic:
                headers = anthropic_protocol.build_headers(api_key)

            # Gemini 协议：x-goog-api-key（同时保留 Bearer 兼容中转）
            elif is_gemini:
                headers = gemini_protocol.build_headers(api_key)
            
            # 获取HTTP客户端
            # 公益站/慢模型（如 Grok 4.5）首包可能超过 160s，原 180/300 过紧
            request_timeout = 480.0
            if task_type in (TASK_IMAGE_CAPTION, TASK_VIDEO_CAPTION):
                request_timeout = 600.0
            client_started = time.perf_counter()
            client = HTTPClientPool.get_client(
                provider=provider_display_name,
                base_url=base_url,
                timeout=request_timeout
            )

            # 前置中断检查：如果 ComfyUI 已经中断了，不启动请求
            from server import PromptServer
            if caption_policy:
                caption_policy.client_time = time.perf_counter() - client_started
            if (cancel_event is not None and cancel_event.is_set()) or getattr(PromptServer.instance, 'execution_interrupted', False):
                return {"success": False, "error": "任务被中断", "interrupted": True}
            
            # 创建统一进度条（自动处理等待→生成→完成的完整生命周期）
            pbar = ProgressBar(
                request_id=request_id,
                service_name=provider_display_name,
                streaming=is_streaming_progress_enabled(),
                task_type=task_type,
                source=source
            )
            
            start_time = time.perf_counter()
            if caption_policy:
                caption_policy.request_start = start_time
            previous_payload = None
            last_error_msg = ""
            
            # 记录上一次失败的原因，供降级重试日志使用（空内容并不等于 HTTP 400）
            last_failure_label = "HTTP 400"
            
            # 三级降级重试循环 (Level 0 -> Level 2)
            for retry_level in range(3):
                if is_responses:
                    current_payload = responses_protocol.filter_payload(initial_payload, retry_level)
                elif is_anthropic:
                    current_payload = anthropic_protocol.filter_payload(initial_payload, retry_level)
                elif is_gemini:
                    current_payload = gemini_protocol.filter_payload(initial_payload, retry_level)
                else:
                    current_payload = cls._filter_payload(initial_payload, retry_level)

                if current_payload == previous_payload:
                    continue  # Do not repeat an identical rejected request.
                if cancel_event is not None and cancel_event.is_set():
                    pbar.cancel('任务被中断')
                    return {'success': False, 'error': '任务被中断', 'interrupted': True}
                previous_payload = current_payload
                if caption_policy:
                    caption_policy.attempts += 1
                
                # 如果不是Level 0，打印降级重试警告（换行输出）
                if retry_level > 0:
                    removed_keys = set(initial_payload.keys()) - set(current_payload.keys())
                    if is_gemini:
                        removed_keys.update(set(initial_payload.get('generationConfig', {})) - set(current_payload.get('generationConfig', {})))
                    removed_str = ", ".join(sorted(removed_keys)) if removed_keys else "无参数变动"
                    try:
                        print(f"\n{WARN_PREFIX} ⚠️ {last_failure_label}，触发Level-{retry_level}降级重试 | 服务:{provider_display_name} | 移除参数:[{removed_str}]", flush=True)
                    except UnicodeEncodeError:
                        # 旧版 Windows 控制台可能无法编码警告图标，不能因此中断降级。
                        print(f"Parameter fallback: Level-{retry_level}", flush=True)
                    
                    # 关键修复：停止旧的进度条后再创建新的，防止线程泄漏
                    if pbar:
                        try:
                            pbar.error(f"Retry Level {retry_level}...") # 标记前一个进度条为错误/重试状态
                        except:
                            pbar._stop_timer()

                    
                    # 重新创建进度条用于新一轮重试
                    pbar = ProgressBar(
                        request_id=request_id,
                        service_name=provider_display_name,
                        extra_info=f"Retry-{retry_level}",
                        streaming=is_streaming_progress_enabled(),
                        task_type=task_type,
                        source=source
                    )
                
                async def _do_stream_request():
                    
                    # 定义请求核心逻辑
                    async def _request_core():
                        async with client.stream('POST', url, headers=headers, json=current_payload, follow_redirects=True) as response:
                            if response.status_code != 200:
                                error_text = await response.aread()
                                try:
                                    error_data = json.loads(error_text)
                                    detail = error_data.get('error') or error_data
                                    msg = (detail.get('message') or detail.get('detail')) if isinstance(detail, dict) else detail
                                    msg = str(msg or f'HTTP {response.status_code}')
                                except:
                                    msg = f'HTTP {response.status_code}: {error_text.decode("utf-8", errors="ignore")}'
                                
                                # 智能识别认证错误
                                from ..utils.common import _is_auth_error
                                auth_error = response.status_code == 401 or _is_auth_error(msg[:500].lower())
                                if auth_error:
                                    msg = "API Key无效或缺失"
                                
                                return {
                                    "success": False, 
                                    "error": safe_detail(msg, api_key, fallback=f'HTTP {response.status_code}'),
                                    "status_code": response.status_code,
                                    "should_retry": response.status_code == 400 and not auth_error
                                }
                            
                            full_content = ""
                            reasoning_content = ""
                            stream_error = None  # 用于捕获流内错误
                            completed = False

                            # JSON 与 SSE 共用认证、取消、进度、过滤及响应错误处理。
                            mime = response.headers.get('content-type', '').lower()
                            is_json = (not is_gemini and not is_anthropic and 'text/event-stream' not in mime
                                       and ('application/json' in mime or not current_payload.get('stream')))
                            parser = responses_protocol.ResponsesParser() if is_responses else None
                            async def response_lines():
                                if is_json:
                                    yield (await response.aread()).decode('utf-8-sig')
                                else:
                                    async for item in response.aiter_lines():
                                        yield item
                            
                            async for line in response_lines():
                                # 此处的循环检查依然保留，作为双重保险
                                if cancel_event is not None and cancel_event.is_set():
                                    raise asyncio.CancelledError()
                                
                                if line.strip() in ('data: [DONE]', 'data:[DONE]'):
                                    if not is_responses:
                                        completed = True
                                    break
                                if not line.strip() or line.startswith((':', 'event:', 'id:', 'retry:')):
                                    continue
                                is_event = line.startswith('data:')
                                if line.startswith("data: "): line = line[6:]
                                elif line.startswith("data:"): line = line[5:]
                                if not line.strip():
                                    continue
                                strict = bool(caption_policy and (is_event or line.lstrip().startswith(('{', '['))))
                                
                                # Responses snapshots and deltas are reconciled per attempt.
                                if is_responses:
                                    try:
                                        parsed = parser.feed(line)
                                    except (ValueError, TypeError, KeyError, AttributeError):
                                        return {'success': False, 'error': 'Responses 数据损坏，未输出不完整的结果。'}
                                    if not parsed:
                                        continue
                                    if parsed.get('error'):
                                        stream_error = str(parsed['error'])
                                        break  # Only parameter errors before any output qualify for retry.
                                    if parsed.get('stop_reason'):
                                        return {'success': False, 'error': f"Responses 未完成输出：{safe_detail(parsed['stop_reason'], api_key)}"}
                                    text = parsed.get('content') or ''
                                    reasoning_content += parsed.get('reasoning') or ''
                                    if text:
                                        if caption_policy and not is_json and not caption_policy.first_text:
                                            caption_policy.first_text = time.perf_counter()
                                        full_content += text
                                        if stream_callback:
                                            stream_callback(text)
                                    count = len(full_content) + len(reasoning_content)
                                    if count:
                                        pbar.set_generating(count)
                                        pbar.update(count)
                                    if parsed.get('complete'):
                                        completed = True
                                        break
                                    continue
                                # --- Anthropic Messages 协议：命名事件流解析 ---
                                if is_anthropic:
                                    try:
                                        parsed = anthropic_protocol.parse_stream_line(line, strict=strict)
                                    except Exception as parse_err:
                                        if caption_policy:
                                            return {'success': False, 'error': 'Anthropic 流式数据损坏，未输出不完整的结果。'}
                                        print(f"\n{WARN_PREFIX} Anthropic SSE 块解析异常: {type(parse_err).__name__}", flush=True)
                                        continue
                                    if not parsed:
                                        continue
                                    if parsed.get('error'):
                                        stream_error = parsed.get('error')
                                        break
                                    _reasoning = parsed.get('reasoning') or ''
                                    _content = parsed.get('content') or ''
                                    if parsed.get('stop_reason'):
                                        return {'success': False, 'error': f"Anthropic 未完成输出：{safe_detail(parsed['stop_reason'], api_key)}，请检查输出上限和服务商限制。"}
                                    completed = completed or parsed.get('complete', False)
                                    if _reasoning:
                                        reasoning_content += _reasoning
                                        _progress = len(full_content) + len(reasoning_content)
                                        pbar.set_generating(_progress)
                                        pbar.update(_progress)
                                    if _content:
                                        if caption_policy and not caption_policy.first_text:
                                            caption_policy.first_text = time.perf_counter()
                                        full_content += _content
                                        if stream_callback: stream_callback(_content)
                                        _progress = len(full_content) + len(reasoning_content)
                                        pbar.set_generating(_progress)
                                        pbar.update(_progress)
                                    continue

                                # --- Gemini 原生协议：SSE 增量解析 ---
                                elif is_gemini:
                                    try:
                                        parsed = gemini_protocol.parse_stream_line(line, strict=strict)
                                    except Exception as parse_err:
                                        if caption_policy:
                                            return {'success': False, 'error': 'Gemini 流式数据损坏，未输出不完整的结果。'}
                                        print(f"\n{WARN_PREFIX} Gemini SSE 块解析异常: {type(parse_err).__name__}", flush=True)
                                        continue
                                    if not parsed:
                                        continue
                                    if parsed.get('error'):
                                        stream_error = parsed.get('error')
                                        break
                                    _reasoning = parsed.get('reasoning') or ''
                                    _content = parsed.get('content') or ''
                                    if parsed.get('stop_reason'):
                                        return {'success': False, 'error': f"Gemini 未完成输出：{safe_detail(parsed['stop_reason'], api_key)}，请检查输出上限和服务商限制。"}
                                    completed = completed or parsed.get('complete', False)
                                    if _reasoning:
                                        reasoning_content += _reasoning
                                        _progress = len(full_content) + len(reasoning_content)
                                        pbar.set_generating(_progress)
                                        pbar.update(_progress)
                                    if _content:
                                        if caption_policy and not caption_policy.first_text:
                                            caption_policy.first_text = time.perf_counter()
                                        full_content += _content
                                        if stream_callback: stream_callback(_content)
                                        _progress = len(full_content) + len(reasoning_content)
                                        pbar.set_generating(_progress)
                                        pbar.update(_progress)
                                    continue

                                try:
                                    chunk = json.loads(line)
                                    # --- 调试日志 (2级): 输出原始流式数据 ---
                                    # print(f"[DEBUG-2] Chunk: {line[:200]}...", flush=True)
                                    
                                    # 关键修复：检测流内错误（部分代理以HTTP 200+SSE方式返回错误）
                                    if chunk.get('error'):
                                        err = chunk['error']
                                        if isinstance(err, dict):
                                            stream_error = str(err.get('message') or err)
                                        else:
                                            stream_error = str(err)
                                        break  # 立即中止流读取
                                    
                                    if chunk.get('choices'):
                                        choice = chunk['choices'][0]
                                        completed = completed or bool(choice.get('finish_reason')) or bool(choice.get('message'))
                                        reason = choice.get('finish_reason')
                                        if reason in ('length', 'content_filter', 'max_tokens', 'error', 'safety', 'tool_calls', 'function_call'):
                                            return {'success': False, 'error': f'模型未正常结束（{reason}），未输出不完整的结果。请检查输出上限与服务商限制。'}
                                        delta = choice.get('delta') or choice.get('message') or {}
                                        content = delta.get('content', '') or ''
                                        if isinstance(content, list):
                                            content = ''.join(p.get('text') or '' for p in content if isinstance(p, dict))
                                        # 针对不同厂商的推理字段进行广谱捕获
                                        reasoning = (
                                            delta.get('reasoning_content', '') or 
                                            delta.get('reasoning', '') or 
                                            delta.get('thinking', '') or 
                                            delta.get('thinking_process', '') or  # 备选
                                            ''
                                        )
                                        if isinstance(reasoning, list):
                                            reasoning = ''.join(p.get('text') or '' for p in reasoning if isinstance(p, dict))
                                        if isinstance(reasoning, str) and reasoning:
                                            reasoning_content += reasoning
                                            progress_count = len(full_content) + len(reasoning_content)
                                            pbar.set_generating(progress_count)
                                            pbar.update(progress_count)
                                        if content:
                                            if caption_policy and not is_json and not caption_policy.first_text:
                                                caption_policy.first_text = time.perf_counter()
                                            full_content += content
                                            if stream_callback: stream_callback(content)
                                            progress_count = len(full_content) + len(reasoning_content)
                                            pbar.set_generating(progress_count)
                                            pbar.update(progress_count)
                                except json.JSONDecodeError:
                                    if is_json:
                                        return {'success': False, 'error': '未收到有效 JSON，请检查接口协议或切换至标准（流式）'}
                                    if strict:
                                        return {'success': False, 'error': '流式数据损坏，未输出不完整的结果。'}
                                    continue  # 非 JSON 行（如注释、空行），正常跳过
                                except asyncio.CancelledError:
                                    raise  # 必须重新抛出，不能被吐掉
                                except Exception as chunk_err:
                                    if caption_policy:
                                        return {'success': False, 'error': '响应数据结构异常，未输出不完整的结果。'}
                                    # 其他异常：记录警告后继续，避免因单块错误中断整个流
                                    print(f"\n{WARN_PREFIX} SSE 块解析异常: {type(chunk_err).__name__}", flush=True)
                                    continue
                            
                            # 如果流中检测到错误，动态判断是否应该触发降级重试
                            if stream_error:
                                # BUG-05 修复: 部分代理（xFlow/Grok等）以 HTTP 200+SSE error 返回参数错误时
                                # 应当触发降级重试，而非直接永久失败
                                _RETRYABLE_STREAM_ERROR_KEYWORDS = [
                                    "unsupported", "invalid parameter", "invalid_request",
                                    "unknown field", "extra inputs", "not supported",
                                    "unrecognized", "unexpected", "disallowed",
                                    "does not support"
                                ]
                                stream_error_lower = str(stream_error).lower()
                                from ..utils.common import _is_auth_error
                                is_retryable_stream_error = not _is_auth_error(stream_error_lower) and any(
                                    kw in stream_error_lower
                                    for kw in _RETRYABLE_STREAM_ERROR_KEYWORDS
                                )
                                return {
                                    "success": False,
                                    "error": safe_detail(stream_error, api_key),
                                    "status_code": 200,  # HTTP层面成功，业务层面失败
                                    "should_retry": is_retryable_stream_error and not (full_content or reasoning_content)
                                }
                            
                            if (caption_policy or is_responses) and full_content and not completed:
                                return {'success': False, 'error': '未收到结束标记，未输出可能不完整的结果。请检查网络或切换至标准（非流式）。'}
                            final_content = full_content
                            if not full_content.strip():
                                return {'success': False, 'error': '模型没有返回正文，请检查接口、思考档位与输出上限，未自动重复计费请求'}
                            # 只有当用户没有开启“过滤思维链”时，才手动把 reasoning_content 拼回去
                            if reasoning_content and not filter_thinking_output:
                                final_content = f"<think>{reasoning_content}</think>\n{full_content}"
                            
                            elapsed_ms = int((time.perf_counter() - start_time) * 1000)
                            pbar.done(char_count=len(final_content), elapsed_ms=elapsed_ms)
                            
                            return {"success": True, "content": final_content}

                    # 定义监视器逻辑：每100ms检查一次中断信号
                    async def _monitor_interrupts(target_task):
                        while not target_task.done():
                            is_interrupted = False
                            if cancel_event is not None and cancel_event.is_set():
                                is_interrupted = True
                            else:
                                try:
                                    from server import PromptServer
                                    if hasattr(PromptServer.instance, 'execution_interrupted') and PromptServer.instance.execution_interrupted:
                                        is_interrupted = True
                                except:
                                    pass
                            
                            if is_interrupted:
                                target_task.cancel()
                                return True
                            await asyncio.sleep(0.1)
                        return False

                    # 并发运行请求和监视器
                    req_task = asyncio.create_task(_request_core())
                    monitor_task = asyncio.create_task(_monitor_interrupts(req_task))
                    
                    try:
                        result = await req_task
                        # 关键修复：API 返回错误时，确保进度条被停止
                        if not result.get("success") and not result.get("interrupted"):
                            if not getattr(pbar, '_closed', False):
                                pbar.error(result.get("error", "API 错误"))
                        return result
                    except asyncio.CancelledError:
                        pbar.cancel(f"{WARN_PREFIX} 任务被中断 | 服务:{provider_display_name}")
                        return {"success": False, "error": "中断", "interrupted": True}
                    finally:
                        if not monitor_task.done():
                            monitor_task.cancel()
                        await asyncio.gather(monitor_task, return_exceptions=True)

                # 执行请求
                try:
                    result = await _do_stream_request()
                except Exception as req_err:
                    error_detail = network_error(req_err, ollama=ollama_compatible)
                    pbar.error(error_detail)
                    return {"success": False, "error": error_detail}

                # 检查结果
                if result["success"]:
                    if retry_level:
                        notify_parameter_fallback(removed_keys)
                    # Ollama 服务成功后尝试卸载模型
                    if ollama_compatible:
                        unload = caption_policy.unload if caption_policy else ollama_unload
                        if unload:
                            await cls._unload_ollama_model(model, {'base_url': base_url, 'auto_unload': True})
                    return result
                
                if result.get("interrupted"):
                    return result

                last_error_msg = result["error"]
                # 200 但内容为空 = 模型把输出预算全用在思考上，与参数被拒不是一回事
                if result.get("status_code") == 200:
                    last_failure_label = "服务端返回参数错误"
                else:
                    last_failure_label = f"HTTP {result.get('status_code') or '400'} 错误"
                
                # 只有 should_retry 为 True (HTTP 400) 且还有重试机会时，才继续循环
                if not result.get("should_retry"):
                    break # 非400错误（如401, 500等），不进行降级重试，直接返回错误
            
            # 所有重试耗尽或非可重试错误
            if 'pbar' in locals() and pbar:
                pbar.error(last_error_msg)
            return {"success": False, "error": last_error_msg}
        
        # 关键修复：单独捕获 CancelledError，确保进度条被正确停止
        except asyncio.CancelledError:
            if 'pbar' in locals() and pbar:
                pbar.cancel(f"{WARN_PREFIX} 任务被外部取消 | 服务:{provider_display_name}")
            return {"success": False, "error": "任务被取消", "interrupted": True}
                    
        except Exception as e:
            # 客户端初始化也可能因代理、证书或 URL 配置失败。
            if isinstance(e, (httpx.HTTPError, httpx.InvalidURL, OSError)):
                detail = network_error(e, ollama=ollama_compatible)
            else:
                detail = safe_detail(format_api_error(e, provider_display_name), api_key)
            if 'pbar' in locals() and pbar:
                pbar.error(detail)
            return {"success": False, "error": detail}
    
    @staticmethod
    async def _unload_ollama_model(model: str, provider_config: Dict[str, Any]):
        """
        卸载Ollama模型以释放显存和内存
        
        参数:
            model: 模型名称
            provider_config: 提供商配置字典
        """
        try:
            # 检查是否启用自动释放
            auto_unload = provider_config.get('auto_unload', True)
            if not auto_unload:
                from ..utils.common import PROCESS_PREFIX
                print(f"{PROCESS_PREFIX} Ollama模型已保留 | 模型:{model}")
                return
            
            await wait_before_ollama_unload()
            
            # 获取base_url
            base_url = provider_config.get('base_url', 'http://localhost:11434').rstrip('/')
            if base_url.endswith('/v1'):
                base_url = base_url[:-3]
            
            # 调用Ollama API卸载模型
            url = f"{base_url}/api/generate"
            payload = {
                "model": model,
                "keep_alive": 0
            }
            
            # 卸载请求复用独立客户端，禁用环境代理，避免本地请求被拦截。
            client = HTTPClientPool.get_client(provider='ollama_unload', base_url=base_url,
                                               timeout=5.0, trust_env=False, follow_redirects=False)
            response = await client.post(url, json=payload, timeout=5.0)
            if response.status_code == 200:
                from ..utils.common import PROCESS_PREFIX
                print(f"{PROCESS_PREFIX} Ollama模型已释放 | 模型:{model}")
                
        except Exception as e:
            from ..utils.common import WARN_PREFIX
            print(f"{WARN_PREFIX} Ollama模型释放失败（不影响结果） | 模型:{model} | 错误:{network_error(e, ollama=True)}")
    
    @classmethod
    def get_provider_display_name(cls, provider: str) -> str:
        """
        获取提供商显示名称
        优先从config_manager获取服务的真实名称，兜底使用provider key
        """
        # 优先尝试从config_manager获取服务名称
        try:
            from ..config_manager import config_manager
            service = config_manager.get_service(provider)
            if service and 'name' in service:
                return service['name']
        except Exception:
            pass
        
        # 兜底直接返回key
        return provider
    
    @classmethod
    def get_provider_base_url(cls, provider: str, config: Optional[Dict[str, Any]] = None) -> Optional[str]:
        """
        获取提供商的base_url
        仅用于custom provider的逻辑，其他情况应直接从config获取
        """
        if provider == 'custom' and config:
            base_url = config.get('base_url')
            # 确保base_url不以/chat/completions结尾
            if base_url and base_url.endswith('/chat/completions'):
                base_url = base_url[:-len('/chat/completions')]
            return base_url
        
        return None

    @staticmethod
    def _sanitize_config_str(s: str) -> str:
        """
        清理配置字符串中的非法字符（如空格、引号、不可见字符等）
        防止因复制粘贴导致的请求失败。
        
        关键修复：传入 None 或非字符串时统一返回空字符串 ""，
        避免后续拼接产生 "Bearer None" 等无效认证头。
        """
        if not s or not isinstance(s, str):
            return ""  # 统一返回空字符串，不返回 None
        # 1. 移除两端空格和常见引号
        s = s.strip().strip('"').strip("'")
        # 2. 移除常见的 Unicode 干扰字符（如 \u2026 省略号）
        # 注意：这里我们选择将其替换为空，因为 API Key 中不应包含这些字符
        s = s.replace('\u2026', '') 
        # 3. 移除不可见的制表符和换行符
        s = s.replace('\t', '').replace('\n', '').replace('\r', '')
        return s
