"""
Google Gemini 原生协议适配层（/v1beta/models/{model}:streamGenerateContent）

职责边界与 anthropic_protocol.py 完全一致：本模块只做「协议翻译」——
把插件内部统一使用的 OpenAI 风格参数翻译成 Gemini generateContent 请求，
并把 Gemini 的 SSE 增量翻译回统一的 {'content':..., 'reasoning':..., 'error':...}。
传输、超时、三级降级重试、进度条、中断/取消仍由 services/openai_base.py 负责。

与 OpenAI 协议的关键差异：
1. 地址不是 /chat/completions，而是 {base}/models/{model}:streamGenerateContent?alt=sse
2. 认证头是 x-goog-api-key（同时附 Authorization: Bearer 兼容中转）
3. 结构是 contents[].parts[]（role 只有 user / model，没有 system）
4. system 提示走顶层 systemInstruction
5. 图片是 inlineData{mimeType, data}（base64）或 fileData{fileUri}
6. 采样参数在 generationConfig 里（temperature / topP / maxOutputTokens）
7. 思维链由 generationConfig.thinkingConfig.thinkingBudget 控制（token 预算）
8. 流式每行是 {"candidates":[{"content":{"parts":[{"text":...,"thought":true}]}}]}
"""

import json
from typing import Any, Dict, List, Optional, Tuple

import httpx

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

# 用户没设 max_tokens 时的兜底值。Gemini 不传 maxOutputTokens 时默认值偏小，
# 长描述会被截断，所以这里显式给一个较大的值。
_DEFAULT_MAX_OUTPUT_TOKENS = 8192

# 多图/长文本任务的最小输出预算
_VISION_MIN_OUTPUT_TOKENS = 4096


def _strip_known_suffixes(url: str) -> str:
    """去掉用户可能误填的完整端点后缀，还原成 base。"""
    clean = (url or "").strip()
    if clean.endswith("#"):
        return clean[:-1].rstrip("/")

    for marker in (":streamGenerateContent", ":generateContent"):
        idx = clean.find(marker)
        if idx != -1:
            clean = clean[:idx]
            break

    clean = clean.rstrip("/")
    if "/models/" in clean:
        # 形如 .../models/gemini-2.5-pro
        clean = clean[: clean.rfind("/models/")]
    elif clean.endswith("/models"):
        clean = clean[: -len("/models")]
    return clean.rstrip("/")


def _normalize_model(model: str) -> str:
    """Gemini 的 REST 路径里模型名不带 models/ 前缀，但用户/列表接口常带。"""
    name = (model or "").strip()
    if name.startswith("models/"):
        name = name[len("models/"):]
    return name


def parse_api_url(raw_url: str, model: str = "") -> str:
    """
    把用户填的 Base URL 解析成最终的流式 generateContent 地址。

    规则：
    1. '#' 结尾 → 强制使用完整地址（去掉 #）
    2. 已含 :generateContent / :streamGenerateContent → 直接使用
    3. 官方域名且没写 /v1beta 或 /v1 → 补 /v1beta
    4. 末尾拼接 /models/{model}:streamGenerateContent?alt=sse

    例：https://generativelanguage.googleapis.com  →  .../v1beta/models/gemini-2.5-pro:streamGenerateContent?alt=sse
        https://my-relay.com/gemini/v1beta            →  .../gemini/v1beta/models/...:streamGenerateContent?alt=sse
    """
    if not raw_url:
        raw_url = DEFAULT_BASE_URL

    url = (raw_url or "").strip()

    if url.endswith("#"):
        return url[:-1].rstrip("/")

    if ":generateContent" in url or ":streamGenerateContent" in url:
        if ":generateContent" in url and ":streamGenerateContent" not in url:
            url = url.replace(":generateContent", ":streamGenerateContent")
        if "alt=sse" not in url:
            url += ("&" if "?" in url else "?") + "alt=sse"
        return url

    base = _strip_known_suffixes(url)

    if "generativelanguage.googleapis.com" in base and "/v1beta" not in base and "/v1/" not in base:
        base = base + "/v1beta"

    model_name = _normalize_model(model)
    if not model_name:
        return f"{base}/models"

    return f"{base}/models/{model_name}:streamGenerateContent?alt=sse"


def build_headers(api_key: str) -> Dict[str, str]:
    """
    Gemini 官方用 x-goog-api-key；部分第三方中转只认 Authorization: Bearer，
    所以两个都发（Google 会忽略多余的 Authorization）。
    """
    headers = {"Content-Type": "application/json"}
    if api_key and api_key.strip():
        key = api_key.strip()
        headers["x-goog-api-key"] = key
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _parse_data_url(url: str) -> Optional[Tuple[str, str]]:
    """解析 data URL，返回 (mime_type, base64_data)。"""
    if not isinstance(url, str) or not url.startswith("data:"):
        return None
    try:
        header, data = url.split(",", 1)
    except ValueError:
        return None
    mime_type = header[5:].split(";")[0].strip() or "image/jpeg"
    return mime_type, data


def _convert_parts(content: Any) -> List[Dict[str, Any]]:
    """把 OpenAI 风格 content 转成 Gemini parts 数组。"""
    if content is None:
        return []

    if isinstance(content, str):
        return [{"text": content}] if content else []

    if not isinstance(content, list):
        return [{"text": str(content)}]

    parts: List[Dict[str, Any]] = []
    for item in content:
        if isinstance(item, str):
            if item:
                parts.append({"text": item})
            continue
        if not isinstance(item, dict):
            continue

        item_type = item.get("type")

        if item_type == "text":
            text = item.get("text") or ""
            if text:
                parts.append({"text": text})

        elif item_type == "image_url":
            image_url = item.get("image_url") or {}
            url = image_url.get("url") if isinstance(image_url, dict) else image_url
            if not url:
                continue
            parsed = _parse_data_url(url)
            if parsed:
                mime_type, data = parsed
                parts.append({"inlineData": {"mimeType": mime_type, "data": data}})
            else:
                parts.append({"fileData": {"mimeType": "image/jpeg", "fileUri": url}})

        elif item_type == "inlineData" or item_type == "inline_data":
            parts.append(item)

    return parts


def convert_messages(messages: List[Dict[str, Any]]) -> Tuple[str, List[Dict[str, Any]]]:
    """把 OpenAI 风格 messages 拆成 (system 文本, Gemini contents)。"""
    system_parts: List[str] = []
    contents: List[Dict[str, Any]] = []

    for msg in messages or []:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        content = msg.get("content")

        if role == "system":
            if isinstance(content, str):
                if content.strip():
                    system_parts.append(content)
            else:
                for part in _convert_parts(content):
                    if "text" in part:
                        system_parts.append(part["text"])
            continue

        gemini_role = "model" if role == "assistant" else "user"
        parts = _convert_parts(content)
        if not parts:
            continue

        # 合并相邻同角色（Gemini 允许，但合并后更省 token，也避免空轮次）
        if contents and contents[-1]["role"] == gemini_role:
            contents[-1]["parts"].extend(parts)
        else:
            contents.append({"role": gemini_role, "parts": parts})

    # Gemini 要求第一个轮次是 user
    while contents and contents[0]["role"] != "user":
        contents.pop(0)

    system_text = "\n\n".join(p for p in system_parts if p)

    if not contents:
        contents = [{"role": "user", "parts": [{"text": system_text or "Please continue."}]}]
        system_text = ""

    return system_text, contents


def build_payload(
    model: str,
    messages: List[Dict[str, Any]],
    temperature: float = 0.7,
    top_p: float = 0.9,
    max_tokens: int = 2000,
    enable_advanced_params: bool = False,
    is_vision_task: bool = False,
    thinking: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    构建 Gemini generateContent 请求体。

    thinking: 由 thinking_control.resolve_thinking_params 生成的
              {'thinkingConfig': {'thinkingBudget': N, 'includeThoughts': True}}；
              为空表示不干预。
    """
    system_text, contents = convert_messages(messages)

    try:
        resolved_max = int(max_tokens) if max_tokens else _DEFAULT_MAX_OUTPUT_TOKENS
    except (TypeError, ValueError):
        resolved_max = _DEFAULT_MAX_OUTPUT_TOKENS
    if resolved_max <= 0:
        resolved_max = _DEFAULT_MAX_OUTPUT_TOKENS
    if is_vision_task:
        resolved_max = max(resolved_max, _VISION_MIN_OUTPUT_TOKENS)

    generation_config: Dict[str, Any] = {"maxOutputTokens": resolved_max}

    if enable_advanced_params or is_vision_task:
        try:
            generation_config["temperature"] = float(temperature)
        except (TypeError, ValueError):
            pass
        try:
            generation_config["topP"] = float(top_p)
        except (TypeError, ValueError):
            pass

    if isinstance(thinking, dict):
        thinking_config = thinking.get("thinkingConfig")
        if isinstance(thinking_config, dict) and thinking_config:
            generation_config["thinkingConfig"] = dict(thinking_config)

    payload: Dict[str, Any] = {
        "contents": contents,
        "generationConfig": generation_config,
    }
    if system_text:
        payload["systemInstruction"] = {"parts": [{"text": system_text}]}

    return payload


def filter_payload(payload: Dict[str, Any], level: int) -> Dict[str, Any]:
    """
    三级降级重试的清洗策略（Gemini 版）。

    Level 0: 完整请求
    Level 1: 去掉采样参数（部分中转对 temperature/topP 敏感）
    Level 2: 再去掉 thinkingConfig（代理可能不认识该字段）
    Level 3: 只留 contents + systemInstruction + maxOutputTokens
    """
    if level <= 0:
        return payload.copy()

    filtered = {
        "contents": payload.get("contents", []),
    }
    if payload.get("systemInstruction"):
        filtered["systemInstruction"] = payload["systemInstruction"]

    generation_config = dict(payload.get("generationConfig") or {})
    if level >= 2:
        generation_config.pop("thinkingConfig", None)
    if level >= 1:
        generation_config.pop("temperature", None)
        generation_config.pop("topP", None)
    if level >= 3:
        generation_config = {"maxOutputTokens": generation_config.get("maxOutputTokens", _DEFAULT_MAX_OUTPUT_TOKENS)}

    if generation_config:
        filtered["generationConfig"] = generation_config
    return filtered


def parse_stream_line(line: str, *, strict=False) -> Optional[Dict[str, Any]]:
    """
    解析一行 SSE，返回 {'content'|'reasoning'|'error': ...}；无内容返回 None。

    Gemini SSE 每行形如：
        data: {"candidates":[{"content":{"parts":[{"text":"你好"}]},"finishReason":"STOP"}]}
    思考片段带 "thought": true。
    """
    if not line:
        return None

    text = line.strip()
    if not text or text.startswith("event:"):
        return None

    if text.startswith("data:"):
        text = text[5:].strip()
    if not text or text == "[DONE]":
        return None

    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        if strict:
            raise
        return None

    # Gemini 非 SSE 兜底：可能是数组包一层
    if isinstance(data, list):
        if not data:
            return None
        data = data[0]
    if not isinstance(data, dict):
        return None

    if data.get("error"):
        err = data["error"]
        if isinstance(err, dict):
            return {"error": err.get("message") or str(err)}
        return {"error": str(err)}

    # 内容被安全策略拦截
    feedback = data.get("promptFeedback") or {}
    if isinstance(feedback, dict) and feedback.get("blockReason"):
        return {"error": f"内容被 Gemini 安全策略拦截: {feedback.get('blockReason')}"}

    candidates = data.get("candidates")
    if not candidates or not isinstance(candidates, list):
        return None

    candidate = candidates[0] or {}
    content = candidate.get("content") or {}
    parts = content.get("parts") or []

    reasoning_parts: List[str] = []
    text_parts: List[str] = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        chunk = part.get("text") or ""
        if not chunk:
            continue
        if part.get("thought"):
            reasoning_parts.append(chunk)
        else:
            text_parts.append(chunk)

    # 同一事件可能同时含思考、正文和停止原因；三者都要保留。
    finish_reason = candidate.get("finishReason")
    parsed = {}
    if reasoning_parts:
        parsed['reasoning'] = ''.join(reasoning_parts)
    if text_parts:
        parsed['content'] = ''.join(text_parts)
    if finish_reason == 'STOP':
        parsed['complete'] = True
    elif finish_reason:
        parsed['stop_reason'] = finish_reason
        if finish_reason != 'MAX_TOKENS' and not (text_parts or reasoning_parts):
            parsed['error'] = f'Gemini 停止生成: {finish_reason}'
    return parsed or None


def fetch_models(base_url: str, api_key: str) -> Dict[str, Any]:
    """
    拉取模型列表：GET {base}/models?pageSize=1000

    返回结构与其它协议一致：{"success": bool, "models": {"llm": [...], "vlm": [...]}}
    """
    try:
        base = _strip_known_suffixes(base_url) if base_url else DEFAULT_BASE_URL
        if "generativelanguage.googleapis.com" in base and "/v1beta" not in base and "/v1/" not in base:
            base = base + "/v1beta"

        url = f"{base}/models?pageSize=1000"
        headers = build_headers(api_key)
        headers["Accept"] = "application/json"

        response = httpx.get(url, headers=headers, timeout=10.0)

        if response.status_code == 401:
            return {"success": False, "error": "API Key错误,认证失败"}
        if response.status_code == 403:
            return {"success": False, "error": "服务端拒绝访问 (HTTP 403)，请检查 API Key 权限"}
        if response.status_code == 404:
            return {"success": False, "error": "API地址错误,未找到模型接口（Gemini 需要 /v1beta 路径）"}
        if response.status_code != 200:
            return {"success": False, "error": f"API返回错误 (HTTP {response.status_code})"}

        data = response.json()
        models = data.get("models") or []
        if not isinstance(models, list) or not models:
            return {"success": False, "error": "未找到任何可用模型"}

        model_ids: List[str] = []
        for model in models:
            if not isinstance(model, dict):
                continue
            name = model.get("name") or ""
            if not name:
                continue
            methods = model.get("supportedGenerationMethods")
            if isinstance(methods, list) and methods and "generateContent" not in methods:
                continue
            model_ids.append(_normalize_model(name))

        if not model_ids:
            return {"success": False, "error": "未找到支持 generateContent 的模型"}

        return {
            "success": True,
            "models": {"llm": model_ids.copy(), "vlm": model_ids.copy()},
        }

    except httpx.TimeoutException:
        return {"success": False, "error": "请求超时,请检查网络连接"}
    except httpx.ConnectError:
        return {"success": False, "error": "无法连接到服务,请检查Base URL"}
    except Exception as e:
        return {"success": False, "error": f"获取模型列表失败: {str(e)}"}
