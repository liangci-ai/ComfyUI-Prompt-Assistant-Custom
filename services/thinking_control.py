"""
Thinking-control parameter registry.

This module only decides which request parameter should be sent to suppress
model reasoning. Transport, retry, and final output filtering live elsewhere.
Keep rules conservative: add a request parameter only when the provider/model
family has a known control surface. Unsupported parameters are removed by the
OpenAI-compatible degradation path.
"""

import re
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
# 思考档位（thinking level）支持
# ---------------------------------------------------------------------------
# 节点上提供 5 个档位，统一用中文原文作为「提交值」，显示名由 locales/*/nodeDefs.json
# 的 options 映射翻译（与 compress_mode 同一机制）。
# 各服务商/协议的参数差异很大，因此这里只做两件事：
#   1) get_thinking_capability() —— 告诉前端「当前模型能选哪几档」，前端据此裁剪下拉框；
#   2) resolve_thinking_params() —— 把档位翻译成该服务商真实认识的请求参数。
# 判定不了的服务商一律只保留「默认（跟随服务设置）」，绝不猜参数，避免服务商 400。

THINKING_LEVELS: List[str] = [
    "默认（跟随服务设置）",
    "关闭",
    "中",
    "高",
    "极高",
]

THINKING_LEVEL_DEFAULT = THINKING_LEVELS[0]
THINKING_LEVEL_OFF = THINKING_LEVELS[1]
THINKING_LEVEL_MEDIUM = THINKING_LEVELS[2]
THINKING_LEVEL_HIGH = THINKING_LEVELS[3]
THINKING_LEVEL_XHIGH = THINKING_LEVELS[4]

# 各 family 支持的档位（顺序与 THINKING_LEVELS 一致，前端直接按此顺序渲染）
_CAPABILITY_LEVELS: Dict[str, List[str]] = {
    # OpenAI 推理模型只有 minimal/low/medium/high，没有 xhigh
    "openai_reasoning": [
        THINKING_LEVEL_DEFAULT, THINKING_LEVEL_OFF,
        THINKING_LEVEL_MEDIUM, THINKING_LEVEL_HIGH,
    ],
    "anthropic": list(THINKING_LEVELS),
    "gemini_native": list(THINKING_LEVELS),
    "gemini_openai": [
        THINKING_LEVEL_DEFAULT, THINKING_LEVEL_OFF,
        THINKING_LEVEL_MEDIUM, THINKING_LEVEL_HIGH,
    ],
    # 只有开/关两种真实状态，档位收窄到「关闭 / 中」
    "qwen": [THINKING_LEVEL_DEFAULT, THINKING_LEVEL_OFF, THINKING_LEVEL_MEDIUM],
    "glm": [THINKING_LEVEL_DEFAULT, THINKING_LEVEL_OFF, THINKING_LEVEL_MEDIUM],
    "deepseek": [THINKING_LEVEL_DEFAULT, THINKING_LEVEL_OFF, THINKING_LEVEL_MEDIUM],
    "ollama": [
        THINKING_LEVEL_DEFAULT, THINKING_LEVEL_OFF,
        THINKING_LEVEL_MEDIUM, THINKING_LEVEL_HIGH,
    ],
    "none": [THINKING_LEVEL_DEFAULT],
}

_CAPABILITY_NOTES: Dict[str, str] = {
    "openai_reasoning": "该模型用 reasoning_effort 控制思考；OpenAI 没有「极高」档，最高为 high。",
    "anthropic": "该模型用 thinking.budget_tokens 控制思考预算：中 4096 / 高 8192 / 极高 16384。",
    "gemini_native": "Gemini 原生协议用 thinkingConfig.thinkingBudget：关闭 0 / 中 4096 / 高 12288 / 极高 24576。",
    "gemini_openai": "Gemini 走 OpenAI 兼容端点时只能发 reasoning_effort（none/medium/high），无法精确控制预算。",
    "qwen": "该模型只有 enable_thinking 开/关，没有强度档位。",
    "glm": "该模型用 thinking.type 开/关，没有强度档位。",
    "deepseek": "该模型用 thinking.type 开/关，没有强度档位。",
    "ollama": "Ollama 用 think 参数；仅部分模型（如 gpt-oss）支持分强度，多数只能开/关。",
    "none": "未能识别该模型的思考控制方式，只会发送「默认（跟随服务设置）」。",
}


def _detect_family(provider: str, model: str) -> str:
    """按「协议 + 模型名」推断思考控制的实现族。"""
    provider_lower = (provider or "").strip().lower()
    model_lower = (model or "").strip().lower()

    # 协议/服务类型优先（Gemini 原生、Ollama、Anthropic）
    if provider_lower in ("gemini", "gemini_native", "google"):
        return "gemini_native"
    if provider_lower == "ollama":
        return "ollama"
    if provider_lower == "anthropic":
        return "anthropic"

    if not model_lower:
        return "none"

    # 先按模型名判族；EXCLUDE_PATTERNS 只用于裁剪掉「关闭」档，而不是整族丢弃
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

    # xAI / GPT-OSS / 纯推理模型等没有可靠档位语义，保持「默认」不动
    return "none"


def _gemini_can_disable_thinking(model: str) -> bool:
    """
    Gemini 原生协议能否真正「关掉」思考。

    官方文档：thinkingBudget=0 只在 Flash / Flash-Lite 上合法；Pro 系列与
    认不出的新模型必须给正预算，否则请求会被判为非法参数。
    """
    model_lower = (model or "").strip().lower()
    return bool(re.search(r"flash|lite", model_lower))


def _levels_for(family: str, model: str) -> List[str]:
    """
    返回该 family 在当前模型上真实可用的档位。

    EXCLUDE_PATTERNS 命中的模型（Gemini Pro、Grok 推理、GPT-OSS、纯推理模型）
    只是「关不掉思考」，因此从可用档位里剔除「关闭」，其余档位照常可用。
    """
    levels = list(_CAPABILITY_LEVELS.get(family, [THINKING_LEVEL_DEFAULT]))
    model_lower = (model or "").strip().lower()
    if _matches(EXCLUDE_PATTERNS, model_lower):
        levels = [level for level in levels if level != THINKING_LEVEL_OFF]
    if family == "gemini_native" and not _gemini_can_disable_thinking(model_lower):
        levels = [level for level in levels if level != THINKING_LEVEL_OFF]
    return levels


def get_thinking_capability(
    provider: str,
    model: str,
    protocol: str = None,
) -> Dict[str, Any]:
    """
    返回当前「服务商 + 模型」可用的思考档位信息，供前端裁剪下拉框。

    返回字段：
        family: 内部实现族名
        levels: 可用档位列表（THINKING_LEVELS 的子集，保持原顺序）
        note:   面向用户的说明（中文，前端直接展示）
        style:  该族使用的参数风格（调试用）
    """
    family = _detect_family(provider, model)
    protocol_lower = (protocol or "").strip().lower()

    # 显式声明「Anthropic 协议」时，即使模型名不是 claude 也按预算语义处理
    if family == "none" and protocol_lower == "anthropic" and model:
        family = "anthropic"
    if protocol_lower == "gemini":
        family = "gemini_native"

    levels = _levels_for(family, model)
    return {
        "family": family,
        "levels": levels,
        "note": _CAPABILITY_NOTES.get(family, _CAPABILITY_NOTES["none"]),
        "style": family,
    }


def _resolve_thinking_params_impl(
    provider: str,
    model: str,
    disable_thinking: bool = True,
    level: str = None,
    protocol: str = None,
) -> Dict[str, Any]:
    """
    把节点上的思考档位翻译成该服务商真实认识的请求参数。

    优先级约定：
        · level 为 None / "默认（不发送）" → 退回原有「关闭思维链」逻辑
          （build_thinking_suppression，保持与旧版本完全一致的行为）；
        · level 明确指定其它档位时，以节点档位为准（节点覆盖服务级开关）。
    无法识别的模型一律返回 {}，不猜参数。
    """
    normalized = (level or "").strip()
    protocol_lower = (protocol or "").strip().lower()

    # Gemini 原生协议「默认」档位：服务级开关打开时用 thinkingBudget=0 关掉思考。
    # 不能用 build_thinking_suppression —— 那套 reasoning_effort/enable_thinking 是
    # OpenAI 生态的字段，Gemini 原生接口会直接 400。
    if protocol_lower == "gemini" and (not normalized or normalized == THINKING_LEVEL_DEFAULT):
        if disable_thinking and _gemini_can_disable_thinking(model):
            return {"thinkingConfig": {"thinkingBudget": 0}}
        return {}

    if not normalized or normalized == THINKING_LEVEL_DEFAULT:
        return build_thinking_suppression(provider, model, disable_thinking=disable_thinking)

    if not model:
        return {}

    family = _detect_family(provider, model)
    if family == "none" and protocol_lower == "anthropic":
        family = "anthropic"
    if protocol_lower == "gemini":
        family = "gemini_native"

    # 模型不支持该档位时，不发送任何参数（由调用方记录日志说明）
    if normalized not in _levels_for(family, model):
        return {}

    if family == "openai_reasoning" or family == "gemini_openai":
        effort = {
            THINKING_LEVEL_OFF: "minimal" if family == "openai_reasoning" else "none",
            THINKING_LEVEL_MEDIUM: "medium",
            THINKING_LEVEL_HIGH: "high",
            THINKING_LEVEL_XHIGH: "high",
        }.get(normalized)
        return {"reasoning_effort": effort} if effort else {}

    if family == "anthropic":
        if normalized == THINKING_LEVEL_OFF:
            # Anthropic 关闭思考的方式是「不传 thinking」，这里不发送任何字段
            return {}
        budget = {
            THINKING_LEVEL_MEDIUM: 4096,
            THINKING_LEVEL_HIGH: 8192,
            THINKING_LEVEL_XHIGH: 16384,
        }.get(normalized)
        return {"thinking": {"type": "enabled", "budget_tokens": budget}} if budget else {}

    if family == "gemini_native":
        budget = {
            THINKING_LEVEL_OFF: 0,
            THINKING_LEVEL_MEDIUM: 4096,
            THINKING_LEVEL_HIGH: 12288,
            THINKING_LEVEL_XHIGH: 24576,
        }.get(normalized)
        if budget is None:
            return {}
        thinking_config: Dict[str, Any] = {"thinkingBudget": budget}
        if budget > 0:
            thinking_config["includeThoughts"] = True
        return {"thinkingConfig": thinking_config}

    if family in ("qwen", "glm", "deepseek"):
        if normalized == THINKING_LEVEL_OFF:
            return {"enable_thinking": False} if family == "qwen" else {"thinking": {"type": "disabled"}}
        return {"enable_thinking": True} if family == "qwen" else {"thinking": {"type": "enabled"}}

    if family == "ollama":
        if normalized == THINKING_LEVEL_OFF:
            return {"think": False}
        return {"think": True}

    return {}


def resolve_thinking_params(
    provider: str,
    model: str,
    disable_thinking: bool = True,
    level: str = None,
    protocol: str = None,
) -> Dict[str, Any]:
    """对外入口：计算参数，并在首次使用时打印一行实际发送的思考参数日志。"""
    params = _resolve_thinking_params_impl(
        provider,
        model,
        disable_thinking=disable_thinking,
        level=level,
        protocol=protocol,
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
    capability = get_thinking_capability(provider, model, protocol=protocol)
    family = capability.get("family", "none")

    selected = (level or THINKING_LEVEL_DEFAULT).strip() or THINKING_LEVEL_DEFAULT
    if selected not in capability.get("levels", []):
        return f"{selected}（当前模型不支持，未发送思考参数）"

    if not params:
        return f"{selected}（该模型无需传参或无法控制，按默认行为）"

    detail = ", ".join(f"{k}={v}" for k, v in params.items())
    return f"{selected} → {detail}（{family}）"
