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
#   3) 参数风格按协议和服务地址选择，模型名只用于所选风格内部的档位映射；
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
    {"id": "none", "label": "不发送思考参数"},
    {"id": "effort", "label": "reasoning_effort（OpenAI/GPT-5、多数兼容网关）"},
    {"id": "responses", "label": "OpenAI Responses · reasoning.effort"},
    {"id": "openrouter", "label": "OpenRouter · reasoning.effort"},
    {"id": "siliconflow", "label": "SiliconFlow · enable_thinking / reasoning_effort"},
    {"id": "anthropic", "label": "Claude · thinking / output_config"},
    {"id": "anthropic_adaptive", "label": "Claude 自适应 · output_config.effort"},
    {"id": "anthropic_budget", "label": "Claude 预算 · thinking.budget_tokens"},
    {"id": "gemini", "label": "Gemini thinkingConfig（仅原生 Gemini）"},
    {"id": "gemini_level", "label": "Gemini 等级 · thinkingLevel"},
    {"id": "gemini_budget", "label": "Gemini 预算 · thinkingBudget"},
    {"id": "deepseek", "label": "DeepSeek · thinking.type + reasoning_effort"},
    {"id": "deepseek_messages", "label": "DeepSeek Messages · thinking.type + output_config.effort"},
    {"id": "switch", "label": "thinking.type 开关（GLM/DeepSeek 原生）"},
    {"id": "glm", "label": "GLM · thinking.type / reasoning_effort"},
    {"id": "qwen", "label": "enable_thinking（Qwen/通义）"},
    {"id": "qwen_budget", "label": "Qwen 预算 · enable_thinking + thinking_budget"},
    {"id": "ollama", "label": "think（Ollama）"},
    {"id": "custom", "label": "自定义（按档位填写 JSON）"},
]

_THINKING_STYLE_IDS = {item["id"] for item in THINKING_STYLES}
_THINKING_STYLE_LABELS = {item["id"]: item["label"] for item in THINKING_STYLES}

# 档位只描述请求意图，不声称供应商支持这些级别。
_EFFORT = dict(zip(THINKING_LEVELS[1:], ('none', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra')))
_BUDGET = dict(zip(THINKING_LEVELS[2:], (1024, 4096, 8192, 16384, 24576, 32768)))
_STYLE_NOTES = {
    'none': '所有档位都不发送思考参数，由服务商决定是否思考。',
    'effort': '按原值发送 reasoning_effort。none、max、ultra 不保证支持。',
    'responses': '按原值发送 reasoning.effort。none、max、ultra 不保证支持。',
    'openrouter': '发送 reasoning.effort，ultra 映射为 max。实际支持取决于上游模型。',
    'siliconflow': '硅基流动：关闭发 false；V4 / GLM-5.2 用 high 或 max，其余用 thinking_budget。',
    'deepseek': '开关用 thinking.type，强度用 reasoning_effort。中和超高映射为 high，ultra 映射为 max。',
    'deepseek_messages': '开关用 thinking.type，强度用 output_config.effort：low、high 或 max。',
    'anthropic': '支持自适应的 Claude 用 output_config.effort；预算模式须让最大 Token 数大于思考预算。',
    'anthropic_adaptive': '发送 adaptive 和 output_config.effort，部分 Claude 无法关闭思考。',
    'anthropic_budget': '最大 Token 数须大于 budget_tokens。Claude 4.7 及更新版本不支持手动预算。',
    'gemini': 'Gemini 3 / 4 用 thinkingLevel，2.5 用 thinkingBudget。部分模型无法关闭。',
    'gemini_level': '使用 thinkingLevel。最低等级也不代表关闭思考。',
    'gemini_budget': '使用 thinkingBudget。Gemini 2.5 Pro 不支持零预算。',
    'switch': '仅开关：关闭为 disabled，其他非默认档均为 enabled。',
    'glm': 'GLM-5.2 起可用 reasoning_effort。GLM-5.3、5.4 不支持关闭。',
    'qwen': '仅开关：关闭为 false，其他非默认档均为 true。',
    'qwen_budget': '开启时同时指定 thinking_budget，预算上限取决于模型。',
    'ollama': 'Ollama 原生使用 think 开关；GPT-OSS 仅支持 low、medium、high。',
    'custom': '仅发送当前协议允许的思考字段。默认档和未填写的档位不发送。',
    'auto': '按接口选择参数风格，不根据第三方模型名推断服务商。',
}

_DIAGNOSTICS = {
    'default': '不发送参数，由服务商决定。',
    'off': '此模型无法可靠关闭思考，不发送关闭参数。',
    'oss': '无法关闭思考，改用 low。',
    'merged': '与其他档位发送相同参数。',
    'unknown': '第三方或未知接口，支持情况需向服务商确认。',
    'unknown_merged': '与其他档位发送相同参数，第三方接口支持情况未知。',
    'unsupported': '超出官方文档列出的支持范围，请求可能被拒绝。',
    'uncertain': '该值仅部分模型或接口支持，请核对服务商文档。',
    'invalid': '自定义参数无效或与当前协议不符，不发送。',
    'missing': '此档未设置参数，不发送。',
    'mapped': '服务商会将此档映射到其他强度。',
    'preview': '仅预览请求字段，未验证模型是否支持。',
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
    candidate = style.strip().lower() if isinstance(style, str) else ''
    return candidate if candidate in _THINKING_STYLE_IDS else ""


_CLAUDE_STYLES = ('anthropic', 'anthropic_adaptive', 'anthropic_budget')
_WIRE_STYLES = {
    # Some Chat gateways take Claude fields as extensions (legacy 'anthropic').
    'chat': ('effort', 'openrouter', 'siliconflow', 'deepseek', 'switch', 'glm',
             'qwen', 'qwen_budget') + _CLAUDE_STYLES,
    'responses': ('responses', 'openrouter'),
    'anthropic': _CLAUDE_STYLES + ('deepseek_messages',),
    'gemini': ('gemini', 'gemini_level', 'gemini_budget'),
    'ollama': ('ollama',),
}
_HOST_STYLES = {
    'api.openai.com': 'effort', 'api.deepseek.com': 'deepseek', 'openrouter.ai': 'openrouter',
    'api.siliconflow.cn': 'siliconflow', 'api.siliconflow.com': 'siliconflow',
    'api.z.ai': 'glm', 'open.bigmodel.cn': 'glm',
    'dashscope.aliyuncs.com': 'qwen', 'dashscope-intl.aliyuncs.com': 'qwen',
    'dashscope-us.aliyuncs.com': 'qwen',
}


def _endpoint(service):
    provider = str(service.get('type') or '').strip().lower()
    try:
        url = urlsplit(str(service.get('base_url') or ''))
        host, path = url.hostname or '', url.path.rstrip('/') + '/'
    except ValueError:
        host, path = '', ''
    if provider in ('google', 'gemini_native'):
        provider = 'gemini'
    if provider not in _WIRE_STYLES or (provider == 'ollama' and '/v1/' in path):
        provider = 'chat'
    return provider, host


def _style_for(wire, host, model, style):
    explicit = _normalize_style(style)
    if explicit in ('custom', 'none') or explicit in _WIRE_STYLES[wire]:
        return explicit
    if wire == 'anthropic' and host == 'api.deepseek.com':
        return 'deepseek_messages'
    if wire == 'responses' and host == 'openrouter.ai':
        return 'openrouter'
    if wire != 'chat':
        return wire
    candidate = _HOST_STYLES.get(host, 'effort')
    if candidate in ('qwen', 'glm') and candidate not in (model or '').lower():
        return 'effort'
    return candidate if model else ''


def service_style(service, model, style=None):
    """Resolve exact host + wire, never infer a Chat gateway's dialect from a name."""
    return _style_for(*_endpoint(service or {}), model, style)


def resolve_thinking_style(provider: str, model: str, style: str = None, protocol: str = None) -> str:
    return service_style({'type': protocol or provider}, model, style)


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


def _valid_fields(fields):
    """Closed JSON grammar. Never copy arbitrary request/payload dictionaries."""
    if type(fields) is not dict or len(fields) > 2:
        return False
    if not fields:
        return True
    efforts = ('none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra')
    for key, value in fields.items():
        if key == 'think':
            if type(value) is not bool and value not in ('low', 'medium', 'high'):
                return False
        elif key == 'reasoning_effort':
            if value not in efforts:
                return False
        elif key == 'enable_thinking':
            if type(value) is not bool:
                return False
        elif key == 'thinking_budget':
            if type(value) is not int or not 0 <= value <= 1048576:
                return False
        elif type(value) is not dict or not 1 <= len(value) <= 2:
            return False
        elif key == 'thinking':
            if value.get('type') not in ('enabled', 'disabled', 'adaptive'):
                return False
            if len(value) == 2:
                budget = value.get('budget_tokens')
                if value['type'] != 'enabled' or type(budget) is not int or not 1024 <= budget <= 1048576:
                    return False
        elif key in ('output_config', 'reasoning'):
            if key == 'reasoning' and value.keys() == {'enabled'}:
                if type(value['enabled']) is not bool:
                    return False
            elif value.keys() != {'effort'} or value['effort'] not in efforts:
                return False
        elif key == 'thinkingConfig':
            if value.keys() == {'thinkingBudget'}:
                budget = value['thinkingBudget']
                if type(budget) is not int or not -1 <= budget <= 1048576:
                    return False
            elif value.keys() != {'thinkingLevel'} or value['thinkingLevel'] not in (
                    'MINIMAL', 'LOW', 'MEDIUM', 'HIGH', 'XHIGH', 'minimal', 'low', 'medium', 'high', 'xhigh'):
                return False
        else:
            return False
    if 'output_config' in fields and 'thinking' not in fields:
        return False
    if len(fields) == 1:
        return True
    if 'thinking' in fields:
        return fields['thinking']['type'] != 'disabled' and ('reasoning_effort' in fields or 'output_config' in fields)
    return fields.get('enable_thinking') is True and ('thinking_budget' in fields or 'reasoning_effort' in fields)


def validate_custom_thinking(custom) -> bool:
    # At most 8 levels × 2 fields × 2 leaves, all strings are short enums.
    return type(custom) is dict and len(custom) <= len(THINKING_LEVELS) and all(
        level in THINKING_LEVELS and _valid_fields(fields) and (level != THINKING_LEVEL_DEFAULT or not fields)
        for level, fields in custom.items()
    )


def _wire_accepts(wire, fields):
    if not fields:
        return True
    if wire == 'responses':
        return fields.keys() == {'reasoning'} and 'effort' in fields['reasoning']
    if wire == 'gemini':
        return fields.keys() == {'thinkingConfig'}
    if wire == 'ollama':
        return fields.keys() == {'think'}
    if wire == 'anthropic':
        return 'thinking' in fields and fields.keys() <= {'thinking', 'output_config'}
    return not ('think' in fields or 'thinkingConfig' in fields)


def validate_custom_for_service(service, custom) -> bool:
    """Validate every level as one profile, including after a protocol change."""
    wire, _ = _endpoint(service or {})
    return validate_custom_thinking(custom) and all(_wire_accepts(wire, fields) for fields in custom.values())


def _claude_adaptive(name):
    return bool(re.search(r'claude[-_. ](?:fable|mythos|(?:opus|sonnet|haiku)[-_. ](?:5\b|5[-_]|4[-_. ][6-9]))', name))


def _claude_always_on(name):
    return bool(re.search(r'claude[-_. ](?:fable|mythos|(?:opus|sonnet)[-_. ]5[-_. ][56](?!\d))', name))


def _gemini_levels(name):
    return bool(re.search(r'gemini[-_. ]?[34](?:[.\-_ ]|$)', name))


def _glm_version(name):
    match = re.search(r'glm[-_. ]?5[.\-_]([234])(?!\d)', name)
    return int(match.group(1)) if match else 0


def _params_for_style(style: str, level: str, model: str = '') -> Dict[str, Any]:
    """Generate only the selected API dialect. Also used for the UI preview."""
    effort = _EFFORT.get(level)
    if not effort:
        return {}
    off = level == THINKING_LEVEL_OFF
    name = (model or '').lower()
    if style == 'effort':
        return {'reasoning_effort': effort}
    if style in ('responses', 'openrouter'):
        if style == 'openrouter' and effort == 'ultra':
            effort = 'max'
        return {'reasoning': {'effort': effort}}
    if style == 'siliconflow':
        if off:
            return {'enable_thinking': False}
        if re.search(r'deepseek[-_.]?v4|glm[-_]?5[.-]2', name):
            strength = 'max' if effort in ('xhigh', 'max', 'ultra') else 'high'
            return {'enable_thinking': True, 'reasoning_effort': strength}
        return {'enable_thinking': True, 'thinking_budget': _BUDGET[level]}
    if style in ('switch', 'deepseek', 'deepseek_messages', 'glm'):
        version = _glm_version(name) if style == 'glm' else 0
        if off and version >= 3:
            return {}
        params = {'thinking': {'type': 'disabled' if off else 'enabled'}}
        if not off and style in ('deepseek', 'deepseek_messages'):
            strength = {'medium': 'high', 'xhigh': 'high', 'ultra': 'max'}.get(effort, effort)
            if style == 'deepseek_messages':
                params['output_config'] = {'effort': strength}
            else:
                params['reasoning_effort'] = strength
        if not off and version:
            strength = 'max' if effort in ('xhigh', 'max', 'ultra') else 'high'
            params['reasoning_effort'] = 'low' if version >= 3 and effort == 'low' else strength
        return params
    if style in ('qwen', 'qwen_budget'):
        if not off and style == 'qwen_budget':
            return {'enable_thinking': True, 'thinking_budget': _BUDGET[level]}
        return {'enable_thinking': not off}
    if style == 'ollama':
        if re.search(r'gpt[-_/.]?oss', name):
            return {'think': effort if effort in ('low', 'medium') else 'low' if off else 'high'}
        return {'think': not off}
    if style in _CLAUDE_STYLES:
        if off:
            return {} if _claude_always_on(name) else {'thinking': {'type': 'disabled'}}
        if style == 'anthropic_adaptive' or (style == 'anthropic' and _claude_adaptive(name)):
            if effort == 'xhigh' and re.search(r'4[-_. ]6(?!\d)', name):
                effort = 'high'
            if effort == 'ultra':
                effort = 'max'
            return {'thinking': {'type': 'adaptive'}, 'output_config': {'effort': effort}}
        return {'thinking': {'type': 'enabled', 'budget_tokens': _BUDGET[level]}}
    if style in _WIRE_STYLES['gemini']:
        if style == 'gemini_level' or (style == 'gemini' and _gemini_levels(name)):
            if off:
                return {}  # no reliable OFF level; MINIMAL is still thinking
            strength = effort if effort in ('low', 'medium') else 'high'
            if effort in ('xhigh', 'max', 'ultra') and re.search(r'gemini[-_. ]?4[-_. ](?:neon|hydrogen)', name):
                strength = 'xhigh'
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
            return {'thinkingConfig': {'thinkingBudget': 0}} if not _gemini_levels(name) and ('flash' in name or 'lite' in name) else {}
        cap = 32768 if 'pro' in name else 24576
        budget = dict(zip(THINKING_LEVELS[2:], (1024, 4096, 12288, 24576, cap, cap)))
        return {'thinkingConfig': {'thinkingBudget': budget[level]}}
    return {}


def model_thinking_params(service, model, level, style=None, custom=None) -> Dict[str, Any]:
    """Pure, shared by preview and request generation. Never read another model's record."""
    if not isinstance(level, str) or level.strip() not in _EFFORT:
        return {}
    level = level.strip()
    wire, host = _endpoint(service or {})
    effective = _style_for(wire, host, model, style)
    if effective == 'custom':
        if not validate_custom_for_service(service, custom):
            return {}
        return deepcopy(custom.get(level, {}))
    return _params_for_style(effective, level, model)


def _official_warning(host, wire, name, params):
    """Static hints about the actual fields. Never send a discovery request."""
    thinking = params.get('thinking', {})
    effort = params.get('reasoning_effort') or params.get('reasoning', {}).get('effort')
    if host == 'api.openai.com':
        if re.fullmatch(r'gpt-5\.4(?:-\d{4}-\d{2}-\d{2})?', name):
            return '' if effort in ('none', 'low', 'medium', 'high', 'xhigh') else 'unsupported'
        if (not effort or effort == 'ultra'
                or (effort == 'none' and re.match(r'(?:gpt-6\.[23]-(?:astra|sol)|o[134](?:-|$)|gpt-5(?:-|$))', name))
                or (effort in ('xhigh', 'max') and re.match(r'(?:o[134](?:-|$)|gpt-5(?:\.1)?(?:-|$))', name))
                or (effort == 'max' and wire == 'chat' and name.startswith('gpt-6.3-astra'))):
            return 'unsupported'
        if effort in ('none', 'max', 'xhigh'):
            return 'uncertain'
    if host == 'api.deepseek.com' and wire == 'responses' and effort in ('medium', 'xhigh', 'ultra'):
        return 'mapped'
    if host in ('api.z.ai', 'open.bigmodel.cn') and _glm_version(name) >= 3:
        if thinking.get('type') == 'disabled' or (effort and effort not in ('low', 'high', 'max')):
            return 'unsupported'
    if host == 'api.anthropic.com':
        mode = thinking.get('type')
        if ((mode == 'enabled' and _claude_adaptive(name) and not re.search(r'4[-_. ]6|mythos-preview', name))
                or (mode == 'adaptive' and re.search(r'claude[-_. ](?:opus|sonnet|haiku)[-_. ]4[-_. ]5', name))
                or (mode == 'disabled' and _claude_always_on(name))):
            return 'unsupported'
    if host == 'generativelanguage.googleapis.com' and wire == 'gemini':
        config = params.get('thinkingConfig', {})
        if (('thinkingLevel' in config and '2.5' in name)
                or ('thinkingBudget' in config and re.search(r'gemini[-_. ]?4', name))
                or (config.get('thinkingBudget') == 0 and ('pro' in name or _gemini_levels(name)))):
            return 'unsupported'
    return ''


def _diagnostic(wire, host, model, style, custom, preview, level):
    if level == THINKING_LEVEL_DEFAULT or style == 'none':
        return 'default'
    params = preview[level]
    if not params:
        if style == 'custom':
            if custom is not None and (not validate_custom_thinking(custom) or custom.get(level)):
                return 'invalid'
            return 'missing'
        return 'off' if level == THINKING_LEVEL_OFF else 'missing'
    if style == 'ollama' and level == THINKING_LEVEL_OFF and params.get('think') == 'low':
        return 'oss'
    warning = _official_warning(host, wire, (model or '').lower(), params)
    if warning:
        return warning
    merged = any(other != level and fields == params for other, fields in preview.items())
    if host not in _HOST_STYLES and host not in ('api.anthropic.com', 'generativelanguage.googleapis.com'):
        return 'unknown_merged' if merged else 'unknown'
    return 'merged' if merged else 'preview'


def thinking_preview(service, model, style, custom=None) -> Dict[str, Any]:
    """Preview all eight choices, including unchecked ones. This is not a live capability probe."""
    wire, host = _endpoint(service or {})
    active = _style_for(wire, host, model, style) or 'auto'
    options = [dict(item) for item in THINKING_STYLES
               if item['id'] in ('auto', 'none', 'custom') + _WIRE_STYLES[wire]]
    preview = {level: model_thinking_params(service, model, level, style, custom) for level in THINKING_LEVELS}
    codes = {level: _diagnostic(wire, host, model, active, custom, preview, level) for level in THINKING_LEVELS}
    diagnostics = {level: _DIAGNOSTICS[code] for level, code in codes.items()}
    example = {level: model_thinking_params(service, model or 'model', level)
               for level in (THINKING_LEVEL_LOW, THINKING_LEVEL_HIGH)}
    return {'style': active, 'style_label': _THINKING_STYLE_LABELS[active], 'note': _STYLE_NOTES[active],
            'levels': list(THINKING_LEVELS), 'preview': preview, 'options': options,
            'diagnostics': diagnostics, 'diagnostic_codes': codes, 'example': example, 'family': wire}


def _resolve_thinking_params_impl(provider: str, model: str, disable_thinking: bool = True,
                                  level: str = None, protocol: str = None, style: str = None) -> Dict[str, Any]:
    return model_thinking_params({'type': protocol or provider}, model, level, style)


def service_thinking(service, model, kind, level):
    """Node choice overrides legacy service suppression. No widget = assistant request."""
    service = service or {}
    selected = next((m for m in service.get(kind + '_models') or []
                     if isinstance(m, dict) and m.get('name') == model), {})
    choice = _normalize_style(selected.get('thinking_style'))
    style = service_style(service, model, choice)
    provider = service.get('type', 'openai_compatible')
    if style == 'none':
        return False, {}
    if level is None:
        # Toolbar assistants have no level picker. Keep legacy conservative suppression.
        off = bool(service.get('disable_thinking', True))
        if not off:
            return False, {}
        if (style == 'effort' and choice in ('', 'auto') and provider != 'ollama') or style == 'ollama':
            return True, build_thinking_suppression(provider, model)
        level = THINKING_LEVEL_OFF
    elif selected.get('thinking_levels') and level not in selected['thinking_levels']:
        level = THINKING_LEVEL_DEFAULT
    params = model_thinking_params(service, model, level, style, selected.get('thinking_custom'))
    if params:
        _log_thinking_once(provider, model, level, params)
    return level == THINKING_LEVEL_OFF, params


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
