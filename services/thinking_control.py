"""
Thinking-control parameter registry.

This module only decides which request parameter should be sent to suppress
model reasoning. Transport, retry, and final output filtering live elsewhere.
Keep rules conservative: add a request parameter only when the provider/model
family has a known control surface. Unsupported parameters are removed by the
OpenAI-compatible degradation path.
"""

import re
import time
from copy import deepcopy
from typing import Any, Dict, List, Tuple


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
#   1) 档位列表对所有模型一律给全：默认 / 关闭 / 低 / 中 / 高 / 超高；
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
]

THINKING_LEVEL_DEFAULT = THINKING_LEVELS[0]
THINKING_LEVEL_OFF = THINKING_LEVELS[1]
THINKING_LEVEL_LOW = THINKING_LEVELS[2]
THINKING_LEVEL_MEDIUM = THINKING_LEVELS[3]
THINKING_LEVEL_HIGH = THINKING_LEVELS[4]
THINKING_LEVEL_XHIGH = THINKING_LEVELS[5]

# 思考参数「风格」：决定档位被翻译成哪一套请求字段
THINKING_STYLE_AUTO = "auto"

THINKING_STYLES: List[Dict[str, str]] = [
    {"id": THINKING_STYLE_AUTO, "label": "自动（按模型名推断）"},
    {"id": "effort", "label": "reasoning_effort（OpenAI/GPT-5、多数兼容网关）"},
    {"id": "anthropic", "label": "thinking 预算（Claude/Anthropic 风格）"},
    {"id": "gemini", "label": "Gemini thinkingConfig（仅原生 Gemini）"},
    {"id": "switch", "label": "thinking.type 开关（GLM/DeepSeek 原生）"},
    {"id": "qwen", "label": "enable_thinking（Qwen/通义）"},
    {"id": "ollama", "label": "think（Ollama）"},
]

_THINKING_STYLE_IDS = {item["id"] for item in THINKING_STYLES}
_THINKING_STYLE_LABELS = {item["id"]: item["label"] for item in THINKING_STYLES}

# 自动模式下：family → 具体风格
# 说明：只有「官方端点才认」的原生开关（thinking.type / enable_thinking / think）
# 与「Claude/Gemini 专用」的预算式字段才单独映射；其余一律走 reasoning_effort ——
# 它是 OpenAI 兼容网关里最通用的字段（DeepSeek/GLM/Qwen 的第三方托管几乎都认，
# 且能表达 high/xhigh），猜错时服务层也会自动剔除参数重试。
_FAMILY_TO_STYLE: Dict[str, str] = {
    "openai_reasoning": "effort",
    "gemini_openai": "effort",
    "deepseek": "effort",
    "glm": "effort",
    "qwen": "effort",
    "anthropic": "anthropic",
    "gemini_native": "gemini",
    "ollama": "ollama",
}

_STYLE_NOTES: Dict[str, str] = {
    "effort": "按 reasoning_effort 发送：关闭=minimal / 低=low / 中=medium / 高=high / 超高=xhigh。若服务商不认 xhigh 会 400，插件会自动剔除思考参数重试。",
    "anthropic": "按 thinking.budget_tokens 发送：低 1024 / 中 4096 / 高 8192 / 超高 16384；关闭 = 不发送 thinking。",
    "gemini": "按 thinkingConfig.thinkingBudget 发送：关闭 0 / 低 1024 / 中 4096 / 高 12288 / 超高 24576。",
    "switch": "按 thinking.type 开关发送：关闭 = disabled，其余 = enabled（该风格没有强度区分，档位只决定开/关）。",
    "qwen": "按 enable_thinking 开关发送：关闭 = false，其余 = true（该风格没有强度区分）。",
    "ollama": "按 think 参数发送：关闭 = false，其余 = true。",
    "auto": "自动：按模型名/协议推断参数风格；推断不出时不发送任何思考参数。",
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
    if re.search(r"gpt[-_/.]?5|^o[134]([-_/.]|$)|chatgpt", model_lower):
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


# 模型级 thinking_style 的短时缓存（避免每次请求都去读一遍 config.json）
_STYLE_CACHE: Dict[Tuple[str, str], Tuple[float, str]] = {}
_STYLE_CACHE_TTL_SECONDS = 10.0


def _lookup_saved_style(provider: str, model: str) -> str:
    """
    从服务商配置里读该模型的 thinking_style（读不到返回空串）。

    provider 通常是「服务类型」（openai_compatible / anthropic / gemini / ollama），
    也兼容服务名或服务 id；因此这里按「类型匹配 → 名字/ID 匹配 → 全部服务」的顺序查找，
    避免调用点必须额外传服务名。
    """
    key = ((provider or "").strip().lower(), (model or "").strip())
    now = time.time()
    cached = _STYLE_CACHE.get(key)
    if cached and now - cached[0] < _STYLE_CACHE_TTL_SECONDS:
        return cached[1]

    style = ""
    try:
        from ..config_manager import config_manager

        services = config_manager.get_all_services() or []
        target = (provider or "").strip().lower()

        candidates = []
        if target:
            for item in services:
                name = str(item.get("name") or "").strip().lower()
                sid = str(item.get("id") or "").strip().lower()
                stype = str(item.get("type") or "").strip().lower()
                if target in (name, sid, stype):
                    candidates.append(item)
            if not candidates:
                candidates = [
                    item for item in services
                    if str(item.get("type") or "").strip().lower() == target
                ]
        if not candidates:
            candidates = services

        found = []
        for service in candidates:
            for model_list_key in ("llm_models", "vlm_models"):
                for item in (service.get(model_list_key) or []):
                    if (item.get("name") or "") == model:
                        value = _normalize_style(item.get("thinking_style"))
                        if value:
                            found.append(value)
                        break
                if found:
                    break
            if found:
                break
        # 同名模型可能出现在多个服务商里：优先取「真正设置过 thinking_style」的那一个
        style = found[0] if found else ""
    except Exception:
        style = ""

    _STYLE_CACHE[key] = (now, style)
    if len(_STYLE_CACHE) > 256:
        _STYLE_CACHE.clear()
    return style


def resolve_thinking_style(
    provider: str,
    model: str,
    style: str = None,
    protocol: str = None,
) -> str:
    """
    决定本次该用哪种参数风格。

    优先级：显式传入 > 模型配置里保存的 thinking_style > auto 推断。
    返回空串表示「推断不出来」，调用方不应发送任何思考参数。
    """
    explicit = _normalize_style(style)
    if explicit and explicit != THINKING_STYLE_AUTO:
        return explicit

    saved = _lookup_saved_style(provider, model)
    if saved and saved != THINKING_STYLE_AUTO:
        return saved

    protocol_lower = (protocol or "").strip().lower()
    if protocol_lower == "gemini":
        return "gemini"
    if protocol_lower == "anthropic":
        return "anthropic"

    family = _detect_family(provider, model)
    return _FAMILY_TO_STYLE.get(family, "")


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


def _gemini_can_disable_thinking(model: str) -> bool:
    """官方约束：thinkingBudget=0 只有 Flash / Flash-Lite 系列合法，Pro 关不掉。"""
    return bool(re.search(r"flash|lite", (model or "").strip().lower()))


def _params_for_style(style: str, level: str) -> Dict[str, Any]:
    """把「档位 + 参数风格」翻译成请求参数。"""
    if style == "effort":
        effort = {
            THINKING_LEVEL_OFF: "minimal",
            THINKING_LEVEL_LOW: "low",
            THINKING_LEVEL_MEDIUM: "medium",
            THINKING_LEVEL_HIGH: "high",
            THINKING_LEVEL_XHIGH: "xhigh",
        }.get(level)
        return {"reasoning_effort": effort} if effort else {}

    if style == "anthropic":
        if level == THINKING_LEVEL_OFF:
            return {}
        budget = {
            THINKING_LEVEL_LOW: 1024,
            THINKING_LEVEL_MEDIUM: 4096,
            THINKING_LEVEL_HIGH: 8192,
            THINKING_LEVEL_XHIGH: 16384,
        }.get(level)
        return {"thinking": {"type": "enabled", "budget_tokens": budget}} if budget else {}

    if style == "gemini":
        budget = {
            THINKING_LEVEL_OFF: 0,
            THINKING_LEVEL_LOW: 1024,
            THINKING_LEVEL_MEDIUM: 4096,
            THINKING_LEVEL_HIGH: 12288,
            THINKING_LEVEL_XHIGH: 24576,
        }.get(level)
        if budget is None:
            return {}
        thinking_config: Dict[str, Any] = {"thinkingBudget": budget}
        if budget > 0:
            thinking_config["includeThoughts"] = True
        return {"thinkingConfig": thinking_config}

    if style == "switch":
        if level == THINKING_LEVEL_OFF:
            return {"thinking": {"type": "disabled"}}
        return {"thinking": {"type": "enabled"}}

    if style == "qwen":
        return {"enable_thinking": level != THINKING_LEVEL_OFF}

    if style == "ollama":
        return {"think": level != THINKING_LEVEL_OFF}

    return {}


def _resolve_thinking_params_impl(
    provider: str,
    model: str,
    disable_thinking: bool = True,
    level: str = None,
    protocol: str = None,
    style: str = None,
) -> Dict[str, Any]:
    """
    把节点上的思考档位翻译成该服务商真实认识的请求参数。

    优先级约定：
        · 默认档 → 完全不发思考相关参数，交给服务商/模型自己的默认行为；
        · 「关闭」档 → 沿用旧版「关闭思维链」开关打开时的抑制逻辑
          （build_thinking_suppression + 提示词「不要思考」指令），
          并按参数风格补充该方言能真关的写法；
        · 其它档位 → 按参数风格翻译成对应强度参数。
    """
    normalized = (level or "").strip()
    # 兼容旧工作流里保存过的档位文案
    if normalized in ("默认（跟随服务设置）", "默认（不发送）", "默认"):
        normalized = THINKING_LEVEL_DEFAULT
    effective_style = resolve_thinking_style(provider, model, style=style, protocol=protocol)

    # 默认档：沿用旧逻辑；唯一特例是 Gemini 原生协议不能用 OpenAI 生态字段    # 默认档：什么都不发 —— 完全不干预服务商/模型自己的默认思考行为
    if not normalized or normalized == THINKING_LEVEL_DEFAULT:
        return {}

    # 「关闭」档：复刻旧版「关闭思维链」开关打开时的效果（抑制参数 + 提示词指令），
    # 并按参数风格补上该方言里「真关闭」的写法，避免只靠模型名正则碰运气。
    if normalized == THINKING_LEVEL_OFF:
        if effective_style == "gemini":
            # Gemini 原生协议只认 thinkingConfig，不能发 OpenAI 方言字段；
            # thinkingBudget=0 仅 Flash / Flash-Lite 合法，Pro 系列关不掉。
            if _gemini_can_disable_thinking(model):
                return {"thinkingConfig": {"thinkingBudget": 0}}
            return {}
        params = build_thinking_suppression(provider, model, disable_thinking=True)
        style_off = {
            "switch": {"thinking": {"type": "disabled"}},
            "qwen": {"enable_thinking": False},
            "ollama": {"think": False},
        }.get(effective_style) or {}
        if style_off:
            params = dict(params or {})
            params.update(style_off)
        return params

    if not model and effective_style != "gemini":
        return {}

    return _params_for_style(effective_style, normalized)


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
    """同一进程内，每个「服务商+模型+档位」只打印一次实际发送的思考参数，避免日志刷屏。"""
    key = (str(provider), str(model), level)
    if key in _LOGGED_THINKING:
        return
    _LOGGED_THINKING.add(key)
    if len(_LOGGED_THINKING) > 256:
        _LOGGED_THINKING.clear()
    try:
        from ..utils.common import PREFIX
    except Exception:
        PREFIX = "[PA]"
    print(f"{PREFIX} 🧠 思考档位: {level} → {params}", flush=True)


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
