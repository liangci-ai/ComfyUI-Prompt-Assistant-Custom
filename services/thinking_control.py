"""
Thinking-control parameter registry.

Shared by the node requests, assistant actions and local parameter preview.
"""

import re
from urllib.parse import urlsplit
from copy import deepcopy
from typing import Any, Dict, List


THINKING_CONTROL_RULES: List[Dict[str, Any]] = [
    {
        "name": "zai_glm_thinking",
        "description": "GLM/Z.AI models with thinking.type control",
        "patterns": [
            r"glm[-_/.]?(4\.5|4\.6|4\.7|5)",
            r"glm[-_/.]?4\.5v",
        ],
        "params": {"thinking": {"type": "disabled"}},
        "sources": ["Z.AI Thinking Mode"],
    },
    {
        "name": "qwen_enable_thinking",
        "description": "Qwen3/Qwen-VL endpoints that accept enable_thinking",
        "patterns": [
            r"qwen[-_/.]?3(?!.*r1)",
            r"qwen.*[-_/.]?vl",
        ],
        "params": {"enable_thinking": False},
        "sources": ["Qwen/DashScope OpenAI-compatible API"],
    },
    {
        "name": "deepseek_thinking",
        "description": "DeepSeek endpoints that accept thinking.type",
        "patterns": [
            r"deepseek[-_/.]?(chat|v3)(?!.*r1)",
        ],
        "params": {"thinking": {"type": "disabled"}},
        "sources": ["DeepSeek thinking mode API"],
    },
    {
        "name": "gemini_flash_reasoning",
        "description": "Gemini Flash/Lite via OpenAI-compatible proxies",
        "patterns": [
            r"gemini[-_/.]?2\.(0|5)[-_/.]?(flash|lite)",
        ],
        "params": {"reasoning_effort": "none"},
        "sources": ["OpenAI-compatible Gemini proxies"],
    },
]


OLLAMA_NATIVE_RULES = {
    "parameter_name": "think",
    "disable_value": False,
    "enable_value": True,
    "supported_patterns": [
        r"deepseek.*(r1|v3)",
        r"qwen.*(3|r1|thinking|vl)",
        r".*thinking",
    ],
    "sources": ["Ollama /api/chat think parameter"],
}


OLLAMA_NATIVE_EXCLUDE_PATTERNS = [
    # Community abliterated/uncensored vision variants often expose Qwen names
    # but do not consistently follow Ollama's native thinking contract.
    r"abliterated",
    r"uncensored",
]


EXCLUDE_PATTERNS = [
    # Google states these cannot be fully disabled; final filtering is the fallback.
    r"gemini[-_/.]?2\.5[-_/.]?pro",
    r"gemini[-_/.]?3[-_/.]?pro",
    # xAI reasoning models currently do not expose a reliable off switch.
    r"grok.*reason",
    r"grok[-_/.]?4",
    # Ollama GPT-OSS accepts only low/medium/high and cannot be fully disabled.
    r"gpt[-_/.]?oss",
    # Reasoning-only families should not be forced with guessed parameters.
    r".*speciale",
]


def _matches(patterns: List[str], model_lower: str) -> bool:
    return any(re.search(pattern, model_lower) for pattern in patterns)


def build_thinking_suppression(
    provider: str,
    model: str,
    disable_thinking: bool = True,
) -> Dict[str, Any]:
    """Return request parameters for thinking control, or an empty dict."""
    if not model:
        return {}

    model_lower = model.strip().lower()
    provider_lower = provider.strip().lower() if provider else ""

    if _matches(EXCLUDE_PATTERNS, model_lower):
        return {}

    if provider_lower == "ollama":
        if _matches(OLLAMA_NATIVE_EXCLUDE_PATTERNS, model_lower):
            return {}
        if _matches(OLLAMA_NATIVE_RULES["supported_patterns"], model_lower):
            value = (
                OLLAMA_NATIVE_RULES["disable_value"]
                if disable_thinking
                else OLLAMA_NATIVE_RULES["enable_value"]
            )
            return {OLLAMA_NATIVE_RULES["parameter_name"]: value}
        return {}

    if not disable_thinking:
        return {}

    for rule in THINKING_CONTROL_RULES:
        if _matches(rule["patterns"], model_lower):
            return deepcopy(rule["params"])

    return {}


def should_append_no_thinking_instruction(
    provider: str,
    model: str,
    disable_thinking: bool = True,
) -> bool:
    if not disable_thinking or not model:
        return False

    provider_lower = provider.strip().lower() if provider else ""
    model_lower = model.strip().lower()

    if provider_lower == "ollama" and _matches(OLLAMA_NATIVE_EXCLUDE_PATTERNS, model_lower):
        return False

    return True


def get_rule_info(provider: str, model: str) -> Dict[str, Any]:
    """Return matching rule details for diagnostics."""
    if not model:
        return {"matched": False}

    model_lower = model.strip().lower()
    provider_lower = provider.strip().lower() if provider else ""

    if _matches(EXCLUDE_PATTERNS, model_lower):
        return {
            "matched": True,
            "rule_name": "excluded",
            "description": "Known model family without a reliable disable parameter",
            "params": {},
            "sources": [],
        }

    if provider_lower == "ollama":
        if _matches(OLLAMA_NATIVE_EXCLUDE_PATTERNS, model_lower):
            return {
                "matched": True,
                "rule_name": "ollama_native_excluded",
                "description": "Community model variant without reliable native thinking control",
                "params": {},
                "sources": [],
            }
        if _matches(OLLAMA_NATIVE_RULES["supported_patterns"], model_lower):
            return {
                "matched": True,
                "rule_name": "ollama_native",
                "description": "Ollama native /api/chat thinking control",
                "params": {OLLAMA_NATIVE_RULES["parameter_name"]: OLLAMA_NATIVE_RULES["disable_value"]},
                "sources": OLLAMA_NATIVE_RULES["sources"],
            }
        return {"matched": False}

    for rule in THINKING_CONTROL_RULES:
        if _matches(rule["patterns"], model_lower):
            return {
                "matched": True,
                "rule_name": rule["name"],
                "description": rule["description"],
                "params": deepcopy(rule["params"]),
                "sources": rule.get("sources", []),
            }

    return {"matched": False}



# ---------------------------------------------------------------------------
# 思考档位（thinking level）支持 —— 档位由用户全权决定
# ---------------------------------------------------------------------------
# 为什么不自动裁剪档位：
#   · 第三方 OpenAI 兼容网关经常「模型名照抄、参数自定」，有的 deepseek 模型能收
#     reasoning_effort=xhigh，有的只能开/关，靠模型名推断必然错；
#   · 供应商是否真的实现了某个档位，没有任何通用接口可以查询；
#   · 猜错的代价远大于收益 —— 用户看得见下拉框里少了档位，却不知道为什么。
# 因此：
#   1) 档位列表对所有模型一律给全：默认 / 关闭 / 低 / 中 / 高 / 超高 / max / ultra；
#   2) 某个模型允许用哪几档，完全由用户在「API 管理器 → 右键模型 → 修改模型参数设置」
#      里勾选（config 里存 thinking_levels 数组；留空 = 全部可用）；
#   3) 参数「风格」也可按模型手动指定（config 里存 thinking_style；默认 auto 按模型名推断）；
#   4) 猜错也不会炸：服务层拿到 400 会自动剔除思考参数重试（见 openai_base.py 降级链）。
# 档位统一用中文原文作为「提交值」，显示名由 locales/*/nodeDefs.json 的 options 映射翻译。

THINKING_LEVELS: List[str] = [
    "默认（不干预）",
    "关闭",
    "低",
    "中",
    "高",
    "超高",
    "max",
    "ultra",
]

THINKING_LEVEL_DEFAULT = THINKING_LEVELS[0]
THINKING_LEVEL_OFF = THINKING_LEVELS[1]
THINKING_LEVEL_LOW = THINKING_LEVELS[2]
THINKING_LEVEL_MEDIUM = THINKING_LEVELS[3]
THINKING_LEVEL_HIGH = THINKING_LEVELS[4]
THINKING_LEVEL_XHIGH = THINKING_LEVELS[5]
THINKING_LEVEL_MAX = THINKING_LEVELS[6]
THINKING_LEVEL_ULTRA = THINKING_LEVELS[7]

# 思考参数「风格」：决定档位被翻译成哪一套请求字段
THINKING_STYLE_AUTO = "auto"

THINKING_STYLES: List[Dict[str, str]] = [
    {"id": THINKING_STYLE_AUTO, "label": "自动（按接口和模型）"},
    {"id": "effort", "label": "reasoning_effort（OpenAI/GPT-5、多数兼容网关）"},
    {"id": "siliconflow", "label": "SiliconFlow · enable_thinking / reasoning_effort"},
    {"id": "anthropic", "label": "Claude · thinking / output_config"},
    {"id": "gemini", "label": "Gemini thinkingConfig（仅原生 Gemini）"},
    {"id": "deepseek", "label": "DeepSeek · thinking.type + reasoning_effort"},
    {"id": "switch", "label": "thinking.type 开关（GLM/DeepSeek 原生）"},
    {"id": "qwen", "label": "enable_thinking（Qwen/通义）"},
    {"id": "ollama", "label": "think（Ollama）"},
]

_THINKING_STYLE_IDS = {item["id"] for item in THINKING_STYLES}
_THINKING_STYLE_LABELS = {item["id"]: item["label"] for item in THINKING_STYLES}

# 档位只描述请求意图，不声称供应商支持这些级别。
_EFFORT = dict(zip(THINKING_LEVELS[1:], ('none', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra')))
_STYLE_NOTES = {
    'effort': '按原值发送 reasoning_effort，关闭尝试 none。max、ultra 仅适用于接受这些值的接口。',
    'siliconflow': '硅基流动：关闭发 false；V4 / GLM-5.2 用 high 或 max，其余用 thinking_budget。',
    'deepseek': '开关用 thinking.type，强度用 reasoning_effort。中和超高映射为 high，ultra 映射为 max。',
    'anthropic': '支持自适应的 Claude 用 output_config.effort；预算模式须让最大 Token 数大于思考预算。',
    'gemini': 'Gemini 3 用 thinkingLevel，2.5 用 thinkingBudget。高档可能合并，部分模型无法关闭。',
    'switch': '仅开关：关闭为 disabled，其他非默认档均为 enabled。',
    'qwen': '仅开关：关闭为 false，其他非默认档均为 true。',
    'ollama': 'Ollama 原生使用 think 开关；GPT-OSS 仅支持 low、medium、high。',
    'auto': '没有匹配的风格，不发送思考参数。',
}


def _detect_family(provider: str, model: str) -> str:
    """按「协议 + 模型名」推断思考控制的实现族（仅用于 auto 风格）。"""
    provider_lower = (provider or "").strip().lower()
    model_lower = (model or "").strip().lower()

    if provider_lower in ("gemini", "gemini_native", "google"):
        return "gemini_native"
    if provider_lower == "ollama":
        return "ollama"
    if provider_lower == "anthropic":
        return "anthropic"

    if not model_lower:
        return "none"

    if re.search(r"claude", model_lower):
        return "anthropic"
    if re.search(r"gemini", model_lower):
        return "gemini_openai"
    if re.search(r"gpt[-_/.]?[56]|^o[134]([-_/.]|$)|chatgpt", model_lower):
        return "openai_reasoning"
    if re.search(r"qwen|qwq", model_lower):
        return "qwen"
    if re.search(r"glm", model_lower):
        return "glm"
    if re.search(r"deepseek", model_lower):
        return "deepseek"

    return "none"


def _normalize_style(style: str) -> str:
    candidate = (style or "").strip().lower()
    return candidate if candidate in _THINKING_STYLE_IDS else ""


def service_style(service, model, style=None):
    """Use the exact service + model record. Never search other lists by model name."""
    provider = service.get('type') or 'openai_compatible'
    try:
        url = urlsplit(str(service.get('base_url') or ''))
        host, path = url.hostname or '', url.path.rstrip('/') + '/'
    except ValueError:
        host, path = '', ''
    if provider == 'ollama' and '/v1/' in path:
        return 'effort'
    if provider in ('anthropic', 'gemini', 'ollama'):
        return provider
    explicit = _normalize_style(style)
    if explicit not in ('', 'auto', 'gemini', 'ollama'):
        return explicit
    lower = model.lower()
    if host in ('api.siliconflow.cn', 'api.siliconflow.com'):
        return 'siliconflow'
    if host == 'api.deepseek.com':
        return 'deepseek'
    if host in ('open.bigmodel.cn', 'api.z.ai') and 'glm' in lower:
        return 'switch'
    if host in ('dashscope.aliyuncs.com', 'dashscope-intl.aliyuncs.com', 'dashscope-us.aliyuncs.com') and 'qwen' in lower:
        return 'qwen'
    return 'auto'


def resolve_thinking_style(provider: str, model: str, style: str = None, protocol: str = None) -> str:
    wire = (protocol or provider or '').lower()
    if wire in ('gemini', 'google', 'gemini_native'):
        return 'gemini'
    if wire in ('anthropic', 'ollama'):
        return wire
    explicit = _normalize_style(style)
    if explicit not in ('', 'auto', 'gemini', 'ollama'):
        return explicit
    # A Claude name behind an OpenAI proxy is not a Messages endpoint.
    return 'effort' if model else ''


def get_thinking_capability(
    provider: str,
    model: str,
    protocol: str = None,
    style: str = None,
) -> Dict[str, Any]:
    """
    返回思考档位信息。**档位一律给全**（不做自动裁剪），由用户自己勾选。

    返回字段：
        family:      内部推断族名（仅调试参考）
        levels:      全部档位（THINKING_LEVELS 全量，保持固定顺序）
        note:        面向用户的说明（中文）
        style:       实际使用的参数风格 id
        style_label: 参数风格的中文标签
    """
    family = _detect_family(provider, model)
    effective_style = resolve_thinking_style(provider, model, style=style, protocol=protocol)
    note = _STYLE_NOTES.get(effective_style or "auto", _STYLE_NOTES["auto"])

    return {
        "family": family,
        "levels": list(THINKING_LEVELS),
        "note": note,
        "style": effective_style,
        "style_label": _THINKING_STYLE_LABELS.get(effective_style, _THINKING_STYLE_LABELS["auto"]),
    }


def _params_for_style(style: str, level: str, model: str = '') -> Dict[str, Any]:
    """Generate only the selected API dialect. Also used for the UI preview."""
    effort = _EFFORT.get(level)
    if not effort:
        return {}
    off = level == THINKING_LEVEL_OFF
    name = model.lower()
    if style == 'effort':
        return {'reasoning_effort': effort}
    if style == 'siliconflow':
        if off:
            return {'enable_thinking': False}
        if re.search(r'deepseek[-_.]?v4|glm[-_]?5[.-]2', name):
            strength = 'max' if effort in ('xhigh', 'max', 'ultra') else 'high'
            return {'enable_thinking': True, 'reasoning_effort': strength}
        budget = dict(zip(THINKING_LEVELS[2:], (1024, 4096, 8192, 16384, 24576, 32768)))
        return {'enable_thinking': True, 'thinking_budget': budget[level]}
    if style in ('switch', 'deepseek'):
        params = {'thinking': {'type': 'disabled' if off else 'enabled'}}
        if not off and style == 'deepseek':
            params['reasoning_effort'] = {'medium': 'high', 'xhigh': 'high', 'ultra': 'max'}.get(effort, effort)
        return params
    if style == 'qwen':
        return {'enable_thinking': not off}
    if style == 'ollama':
        if re.search(r'gpt[-_/.]?oss', name):
            return {'think': effort if effort in ('low', 'medium') else 'low' if off else 'high'}
        return {'think': not off}
    if style == 'anthropic':
        if off:
            return {'thinking': {'type': 'disabled'}}
        # 4.6+ supports adaptive thinking; 4.7+ rejects manual budgets.
        modern = re.search(r'claude[-_. ](opus|sonnet)[-_. ]4[-_. ]([6-9])', name)
        if modern:
            family, minor = modern.groups()
            if effort == 'xhigh' and minor == '6':
                effort = 'high'
            if effort in ('max', 'ultra'):
                effort = 'max' if family == 'opus' else 'high'
            return {'thinking': {'type': 'adaptive'}, 'output_config': {'effort': effort}}
        budget = dict(zip(THINKING_LEVELS[2:], (1024, 4096, 8192, 16384, 24576, 32768)))
        return {'thinking': {'type': 'enabled', 'budget_tokens': budget[level]}}
    if style == 'gemini':
        if re.search(r'gemini[-_. ]?3(?:[.\-_ ]|$)', name):
            if off:
                return {}  # no reliable OFF level; MINIMAL is still thinking
            strength = effort if effort in ('low', 'medium') else 'high'
            if strength == 'medium' and re.search(r'gemini-3(?:\.0)?-pro', name):
                strength = 'high'
            # Gemini 3.1 Flash Image and Flash Lite Image only expose
            # MINIMAL/HIGH thinking levels.  Keep both the stable and preview
            # model names on the same supported mapping; LOW/MEDIUM would be
            # rejected by the upstream API.
            if re.search(r'flash(?:-lite)?-image', name) and strength != 'high':
                strength = 'minimal'
            return {'thinkingConfig': {'thinkingLevel': strength.upper()}}
        if off:
            return {'thinkingConfig': {'thinkingBudget': 0}} if 'flash' in name or 'lite' in name else {}
        cap = 32768 if 'pro' in name else 24576
        budget = dict(zip(THINKING_LEVELS[2:], (1024, 4096, 12288, 24576, cap, cap)))
        return {'thinkingConfig': {'thinkingBudget': budget[level]}}
    return {}


def _resolve_thinking_params_impl(provider: str, model: str, disable_thinking: bool = True,
                                  level: str = None, protocol: str = None, style: str = None) -> Dict[str, Any]:
    normalized = (level or '').strip()
    if normalized not in _EFFORT:
        return {}
    effective = resolve_thinking_style(provider, model, style=style, protocol=protocol)
    return _params_for_style(effective, normalized, model)


def service_thinking(service, model, kind, level):
    """Node choice overrides legacy service suppression. No widget = assistant request."""
    service = service or {}
    selected = next((m for m in service.get(kind + '_models', []) if m.get('name') == model), {})
    style = service_style(service, model, selected.get('thinking_style'))
    provider = service.get('type', 'openai_compatible')
    if level is None:
        # Toolbar assistants have no level picker. Keep legacy conservative suppression.
        off = bool(service.get('disable_thinking', True))
        if not off:
            return False, {}
        if style == 'auto' or (provider == 'ollama' and style == 'ollama'):
            return True, build_thinking_suppression(provider, model)
        level = THINKING_LEVEL_OFF
    elif selected.get('thinking_levels') and level not in selected['thinking_levels']:
        level = THINKING_LEVEL_DEFAULT
    wire = 'openai' if provider == 'ollama' and style == 'effort' else provider
    return level == THINKING_LEVEL_OFF, resolve_thinking_params(provider, model, level=level, style=style, protocol=wire)


def resolve_thinking_params(
    provider: str,
    model: str,
    disable_thinking: bool = True,
    level: str = None,
    protocol: str = None,
    style: str = None,
) -> Dict[str, Any]:
    """对外入口：计算参数，并在首次使用时打印一行实际发送的思考参数日志。"""
    params = _resolve_thinking_params_impl(
        provider,
        model,
        disable_thinking=disable_thinking,
        level=level,
        protocol=protocol,
        style=style,
    )
    normalized = (level or "").strip()
    if params and normalized and normalized != THINKING_LEVEL_DEFAULT:
        _log_thinking_once(provider, model, normalized, params)
    return params


_LOGGED_THINKING = set()


def _log_thinking_once(provider: str, model: str, level: str, params: Dict[str, Any]) -> None:
    """同一进程内，每个「服务商+模型+档位」只打印一次拟发送的思考参数，避免日志刷屏。"""
    key = (str(provider), str(model), level, str(params))
    if key in _LOGGED_THINKING:
        return
    _LOGGED_THINKING.add(key)
    if len(_LOGGED_THINKING) > 256:
        _LOGGED_THINKING.clear()
    try:
        from ..utils.common import PREFIX
    except Exception:
        PREFIX = "[PA]"
    print(f"{PREFIX} 🧠 思考档位（首选参数）: {level} → {params}", flush=True)


def get_thinking_level_label(provider: str, model: str, level: str, protocol: str = None) -> str:
    """把档位 + 模型翻译成一句中文说明，用于运行日志（让用户知道实际发了什么参数）。"""
    params = resolve_thinking_params(provider, model, level=level, protocol=protocol)
    style = resolve_thinking_style(provider, model, protocol=protocol)
    style_label = _THINKING_STYLE_LABELS.get(style, _THINKING_STYLE_LABELS["auto"])

    selected = (level or THINKING_LEVEL_DEFAULT).strip() or THINKING_LEVEL_DEFAULT
    if not params:
        return f"{selected}（未发送思考参数，风格：{style_label}）"

    detail = ", ".join(f"{k}={v}" for k, v in params.items())
    return f"{selected} → {detail}（风格：{style_label}）"
