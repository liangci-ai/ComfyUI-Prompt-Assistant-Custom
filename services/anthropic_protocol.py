"""
Anthropic Messages 协议适配层

职责边界（重要）：
本模块只做"协议翻译"——把插件内部统一使用的 OpenAI 风格参数，翻译成
Anthropic /v1/messages 协议的请求，并把 Anthropic 的 SSE 事件流翻译回统一的
{'content': ..., 'reasoning': ..., 'error': ...} 增量结构。

传输、超时、三级降级重试、进度条、ComfyUI 中断/取消等全部**不在这里**，
仍然由 services/openai_base.py 里的统一管线负责。这样两种协议共享同一套
交互行为，不会出现"某个协议没有进度条/不能中断"的割裂。

与 OpenAI 协议的关键差异（这也是直接把 OpenAI 请求发给 Anthropic 会失败的原因）：
1. 认证头是 x-api-key + anthropic-version，不是 Authorization: Bearer
2. system 是顶层参数，不能作为 messages 里的一条消息
3. max_tokens 是必填字段
4. 图片是 {"type":"image","source":{...}} 而不是 {"type":"image_url",...}
5. 流式是命名事件（message_start / content_block_delta / ...），
   正文在 delta.text，思维链在 delta.thinking
6. 未知字段会被拒绝，所以 OpenAI 专用参数必须剔除
7. temperature 取值范围是 0~1（OpenAI 允许到 2）
"""

import json
import re
from typing import Any, Dict, List, Optional, Tuple

import httpx

# Anthropic 要求的协议版本头。这个值自 Claude API 发布以来保持稳定。
ANTHROPIC_VERSION = "2023-06-01"

# Anthropic 的 temperature 上限是 1.0，超出会 400
_TEMPERATURE_MAX = 1.0

# max_tokens 是必填项。用户没设或设成 0 时的兜底值。
_DEFAULT_MAX_TOKENS = 2048

# 思考型模型（模型名含 thinking）的 max_tokens 下限。
# 思考会先消耗一部分 token，给太小会出现"思考完就被截断、正文为空"，
# 表现为插件报"响应内容为空"。
_THINKING_MIN_MAX_TOKENS = 4096

# 允许出现在请求体里的字段白名单。Anthropic 对未知字段是严格拒绝的，
# 所以宁可漏发也不要多发。
_ALLOWED_PAYLOAD_KEYS = {
    "model", "messages", "system", "max_tokens", "stream",
    "temperature", "top_p", "top_k", "stop_sequences", "metadata", "thinking",
}


def parse_api_url(raw_url: str) -> str:
    """
    把用户填的 Base URL 解析成最终的 /messages 请求地址。

    规则（与 OpenAI 分支保持一致的心智模型）：
    1. '#' 结尾  → 强制使用完整地址（去掉 #，不再拼接）
    2. 已含 /messages → 直接使用
    3. 官方域名且没写 /v1 → 补上 /v1
    4. 其他 → 末尾拼接 /messages

    例：https://api.justwoker.icu/v1  →  https://api.justwoker.icu/v1/messages
    """
    if not raw_url:
        return ''

    url = raw_url.strip()

    # 规则1：井号强制模式
    if url.endswith('#'):
        return url[:-1].rstrip('/')

    # 规则2：已经是完整端点
    if '/messages' in url:
        return url.rstrip('/')

    url = url.rstrip('/')

    # 规则3：官方域名兜底补 /v1（第三方中转的路径千奇百怪，不做猜测）
    if 'api.anthropic.com' in url and '/v1' not in url:
        url = url + '/v1'

    # 规则4：常规拼接
    return url + '/messages'


def build_headers(api_key: str) -> Dict[str, str]:
    """
    构建 Anthropic 请求头。

    x-api-key 是官方规范。同时附带 Authorization: Bearer 是为了兼容
    部分第三方中转（One API / New API 等）——它们的 /v1/messages 端点
    有的只认 Bearer。Anthropic 官方会忽略多出来的 Authorization 头，
    所以两个都发是安全的。
    """
    headers = {
        "Content-Type": "application/json",
        "anthropic-version": ANTHROPIC_VERSION,
    }
    if api_key and api_key.strip():
        key = api_key.strip()
        headers["x-api-key"] = key
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _parse_data_url(url: str) -> Optional[Tuple[str, str]]:
    """
    解析 data URL，返回 (media_type, base64_data)。不是 data URL 则返回 None。

    插件内部的 utils.common.preprocess_image 统一输出
    'data:image/jpeg;base64,...'，所以正常路径下 media_type 恒为 image/jpeg；
    这里仍然按实际内容解析，避免以后上游改了输出格式时静默出错。
    """
    if not isinstance(url, str) or not url.startswith('data:'):
        return None
    try:
        header, data = url.split(',', 1)
    except ValueError:
        return None
    media_type = header[5:].split(';')[0].strip() or 'image/jpeg'
    return media_type, data


def _convert_content(content: Any) -> List[Dict[str, Any]]:
    """
    把 OpenAI 风格的 content 转成 Anthropic 的内容块数组。

    支持：
    - 纯字符串
    - [{"type":"text","text":...}, {"type":"image_url","image_url":{"url":...}}]
    """
    if content is None:
        return []

    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []

    if not isinstance(content, list):
        return [{"type": "text", "text": str(content)}]

    blocks: List[Dict[str, Any]] = []
    for item in content:
        if isinstance(item, str):
            if item:
                blocks.append({"type": "text", "text": item})
            continue
        if not isinstance(item, dict):
            continue

        item_type = item.get('type')

        if item_type == 'text':
            text = item.get('text') or ''
            if text:
                blocks.append({"type": "text", "text": text})

        elif item_type == 'image_url':
            image_url = item.get('image_url') or {}
            url = image_url.get('url') if isinstance(image_url, dict) else image_url
            if not url:
                continue
            parsed = _parse_data_url(url)
            if parsed:
                media_type, data = parsed
                blocks.append({
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": data,
                    }
                })
            else:
                # 远程图片地址：Anthropic 支持 url 型 source
                blocks.append({
                    "type": "image",
                    "source": {"type": "url", "url": url}
                })

        elif item_type == 'image':
            # 已经是 Anthropic 格式，原样透传
            blocks.append(item)

    return blocks


def convert_messages(messages: List[Dict[str, Any]]) -> Tuple[str, List[Dict[str, Any]]]:
    """
    把 OpenAI 风格的 messages 拆成 (system 文本, Anthropic messages)。

    处理三件事：
    1. 抽出所有 system 消息合并成顶层 system 字符串
    2. content 转成 Anthropic 内容块
    3. 规范化角色序列：合并相邻同角色消息，确保首条是 user
    """
    system_parts: List[str] = []
    converted: List[Dict[str, Any]] = []

    for msg in messages or []:
        if not isinstance(msg, dict):
            continue
        role = msg.get('role')
        content = msg.get('content')

        if role == 'system':
            if isinstance(content, str):
                if content.strip():
                    system_parts.append(content)
            else:
                # system 理论上不会是多模态，但兜底把文本块抽出来
                for block in _convert_content(content):
                    if block.get('type') == 'text':
                        system_parts.append(block['text'])
            continue

        if role not in ('user', 'assistant'):
            role = 'user'

        blocks = _convert_content(content)
        if not blocks:
            continue

        # 合并相邻同角色消息（Anthropic 要求 user/assistant 交替）
        if converted and converted[-1]['role'] == role:
            converted[-1]['content'].extend(blocks)
        else:
            converted.append({"role": role, "content": blocks})

    # 必须以 user 开头：丢掉开头多余的 assistant 消息
    while converted and converted[0]['role'] != 'user':
        converted.pop(0)

    system_text = "\n\n".join(p for p in system_parts if p)

    # 极端兜底：没有任何用户消息时，用 system 内容顶上，避免 400
    if not converted:
        converted = [{
            "role": "user",
            "content": [{"type": "text", "text": system_text or "Please continue."}]
        }]

    return system_text, converted


def build_payload(
    model: str,
    messages: List[Dict[str, Any]],
    temperature: float = 0.7,
    top_p: float = 0.9,
    max_tokens: int = 2000,
    enable_advanced_params: bool = False,
    is_vision_task: bool = False,
) -> Dict[str, Any]:
    """
    构建 Anthropic /v1/messages 请求体。

    注意：这里**不接受** thinking_extra。那些参数（enable_thinking /
    reasoning_effort / think 等）是 OpenAI 生态的方言，Anthropic 会因为
    未知字段直接 400。当前 thinking_control 的规则表也不匹配 claude-*，
    所以丢弃不会损失任何功能。
    """
    system_text, converted = convert_messages(messages)

    # max_tokens 必填
    try:
        resolved_max_tokens = int(max_tokens) if max_tokens else _DEFAULT_MAX_TOKENS
    except (TypeError, ValueError):
        resolved_max_tokens = _DEFAULT_MAX_TOKENS
    if resolved_max_tokens <= 0:
        resolved_max_tokens = _DEFAULT_MAX_TOKENS

    # 思考型模型抬高下限，防止"只输出思考、正文为空"
    if 'thinking' in (model or '').lower():
        resolved_max_tokens = max(resolved_max_tokens, _THINKING_MIN_MAX_TOKENS)

    payload: Dict[str, Any] = {
        "model": model,
        "messages": converted,
        "max_tokens": resolved_max_tokens,
        "stream": True,
    }

    if system_text:
        payload["system"] = system_text

    # 与 OpenAI 分支保持一致：只有开启高级参数或视觉任务时才发采样参数
    if enable_advanced_params or is_vision_task:
        try:
            temp = float(temperature)
        except (TypeError, ValueError):
            temp = 0.7
        # Anthropic 的 temperature 上限是 1.0
        payload["temperature"] = max(0.0, min(temp, _TEMPERATURE_MAX))
        # Claude models can reject simultaneous top_p and temperature.
        if re.search(r'claude[-_. ]opus[-_. ]4[-_. ][789]', model.lower()):
            payload.pop('temperature', None)

    return {k: v for k, v in payload.items() if k in _ALLOWED_PAYLOAD_KEYS}


def filter_payload(payload: Dict[str, Any], level: int) -> Dict[str, Any]:
    """
    三级降级重试的清洗策略（Anthropic 版）。

    Level 0: 完整请求
    Level 1: 去掉采样参数与 thinking（Anthropic 官方建议 temperature 与 top_p 不同时使用，
             部分中转会因此报 400）
    Level 2: 最小可用集。注意 max_tokens 和 system 必须保留 —— max_tokens 是必填，
             system 丢了会让模型行为完全跑偏。
    """
    if level <= 0:
        return payload.copy()

    filtered = payload.copy()

    for key in ("top_p", "top_k", "thinking", "output_config", "metadata", "stop_sequences"):
        filtered.pop(key, None)

    if level >= 2:
        core_keys = ["model", "messages", "max_tokens", "stream", "system"]
        filtered = {k: filtered[k] for k in core_keys if k in filtered}

    return filtered


def parse_stream_line(line: str, *, strict=False) -> Optional[Dict[str, Any]]:
    """
    解析一行 SSE，返回统一的增量结构；无内容的行返回 None。

    返回值:
        {'content': str}   正文增量
        {'reasoning': str} 思维链增量
        {'error': str}     流内错误
        None               本行无需处理（event: 行、ping、心跳、空行等）

    额外兜底：部分中转的 /v1/messages 端点其实回的是 OpenAI 格式
    （choices[].delta），这里一并识别，避免出现"请求成功但内容为空"。
    """
    if not line:
        return None

    text = line.strip()
    if not text:
        return None

    # 事件名行不携带数据
    if text.startswith('event:'):
        return None

    if text.startswith('data:'):
        text = text[5:].strip()

    if not text or text == '[DONE]':
        return None

    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        if strict:
            raise
        return None

    if not isinstance(data, dict):
        return None

    event_type = data.get('type')

    if event_type == 'message_delta':
        reason = (data.get('delta') or {}).get('stop_reason')
        if reason:
            return {'complete': True} if reason in ('end_turn', 'stop_sequence') else {'stop_reason': reason}
    if event_type == 'message_stop':
        return {'complete': True}

    if event_type == 'content_block_delta':
        delta = data.get('delta') or {}
        delta_type = delta.get('type')
        if delta_type == 'text_delta':
            return {'content': delta.get('text') or ''}
        if delta_type == 'thinking_delta':
            return {'reasoning': delta.get('thinking') or ''}
        # input_json_delta（工具调用）等类型本插件用不到
        return None

    if event_type == 'content_block_start':
        block = data.get('content_block') or {}
        block_type = block.get('type')
        if block_type == 'text' and block.get('text'):
            return {'content': block.get('text')}
        if block_type == 'thinking' and block.get('thinking'):
            return {'reasoning': block.get('thinking')}
        return None

    if event_type == 'error':
        err = data.get('error') or {}
        if isinstance(err, dict):
            return {'error': err.get('message') or str(err)}
        return {'error': str(err)}

    if event_type in ('message_start', 'message_delta', 'message_stop',
                      'content_block_stop', 'ping'):
        return None

    # --- 兜底分支 ---

    # 未带 type 的顶层错误
    if data.get('error'):
        err = data['error']
        if isinstance(err, dict):
            return {'error': err.get('message') or str(err)}
        return {'error': str(err)}

    # 中转返回 OpenAI 格式
    choices = data.get('choices')
    if choices and isinstance(choices, list):
        delta = choices[0].get('delta') or {}
        content = delta.get('content') or ''
        reasoning = (
            delta.get('reasoning_content') or
            delta.get('reasoning') or
            delta.get('thinking') or
            ''
        )
        if reasoning:
            return {'reasoning': reasoning}
        if content:
            return {'content': content}

    return None


def fetch_models(base_url: str, api_key: str) -> Dict[str, Any]:
    """
    拉取模型列表。

    Anthropic 官方与主流中转都提供 GET {base}/models，返回
    {"data": [{"id": ...}, ...]}，与 OpenAI 的形状一致，差别只在认证头。
    """
    try:
        clean = (base_url or '').strip().rstrip('/')
        if clean.endswith('#'):
            clean = clean[:-1].rstrip('/')
        # 用户可能直接把 /v1/messages 填进来了
        if clean.endswith('/messages'):
            clean = clean[:-len('/messages')].rstrip('/')

        url = f"{clean}/models"
        headers = build_headers(api_key)
        headers["Accept"] = "application/json"

        response = httpx.get(url, headers=headers, timeout=10.0)

        if response.status_code == 401:
            return {"success": False, "error": "API Key错误,认证失败"}
        if response.status_code == 403:
            return {
                "success": False,
                "error": "服务端拒绝访问 (HTTP 403)，该地址可能被服务商或防火墙限制"
            }
        if response.status_code == 404:
            return {"success": False, "error": "API地址错误,未找到模型接口"}
        if response.status_code != 200:
            return {
                "success": False,
                "error": f"API返回错误 (HTTP {response.status_code})"
            }

        data = response.json()
        models = data.get('data') or data.get('models') or []
        model_ids = [m['id'] for m in models if isinstance(m, dict) and 'id' in m]
        if not model_ids:
            model_ids = [m['name'] for m in models if isinstance(m, dict) and 'name' in m]

        if not model_ids:
            return {"success": False, "error": "未找到任何可用模型"}

        return {
            "success": True,
            "models": {
                "llm": model_ids.copy(),
                "vlm": model_ids.copy(),
            }
        }

    except httpx.TimeoutException:
        return {"success": False, "error": "请求超时,请检查网络连接"}
    except httpx.ConnectError:
        return {"success": False, "error": "无法连接到服务,请检查Base URL"}
    except Exception as e:
        return {"success": False, "error": f"获取模型列表失败: {str(e)}"}
