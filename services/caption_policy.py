"""ImageCaptionNode only. Keep workflow values stable across UI languages."""
from dataclasses import dataclass
from time import perf_counter

from .openai_base import (_comfy_user_settings, _setting_bool, _setting_int,
                          SETTING_VISION_MAX_TOKENS, always_send_max_tokens, resolve_max_tokens)
from .thinking_control import THINKING_LEVEL_DEFAULT, THINKING_LEVEL_OFF, resolve_thinking_params, service_style
from ..utils.common import WARN_PREFIX


REQUEST_MODES = {'inherit': '跟随设置', 'standard': '标准（流式）',
                 'json': '标准（非流式）', 'minimal': '精简（非流式）'}
MODE_SETTING = 'PromptAssistant.Settings.CaptionRequestMode'
TIMING_SETTING = 'PromptAssistant.Settings.CaptionTiming'


def caption_mode(node_value, model_value):
    for value in (node_value, model_value, _comfy_user_settings().get(MODE_SETTING)):
        for key, label in REQUEST_MODES.items():
            if key != 'inherit' and value in (key, label):
                return key
    return 'standard'


def caption_limit(provider, model_limit, advanced, minimal):
    if minimal:
        return None
    if (advanced or provider == 'anthropic' or always_send_max_tokens()
            or _setting_int(SETTING_VISION_MAX_TOKENS) > 0):
        return resolve_max_tokens(model_limit, True)
    return None


caption_style = service_style


@dataclass
class CaptionPolicy:
    mode: str
    level: str
    params: dict
    limit: int | None
    advanced: bool
    filter_output: bool
    unload: bool
    timing: bool
    started: float
    image_time: float = 0
    client_time: float = 0
    request_start: float = 0
    first_text: float = 0
    attempts: int = 0

    @classmethod
    def create(cls, service, config, level, mode):
        provider = service.get('type') or 'openai_compatible'
        native = provider in ('anthropic', 'gemini', 'ollama')
        mode = caption_mode(mode, config.get('caption_mode'))
        if native and mode != 'standard':
            print(f'{WARN_PREFIX} {provider} 使用标准流式请求，非流式模式仅适用于 OpenAI 兼容服务')
            mode = 'standard'
        minimal = mode == 'minimal'
        level = level or THINKING_LEVEL_DEFAULT
        allowed = config.get('thinking_levels') or []
        if level != THINKING_LEVEL_DEFAULT and (minimal or (allowed and level not in allowed)):
            reason = '精简模式不发送思考参数' if minimal else '该模型未勾选此档位'
            print(f'{WARN_PREFIX} {reason}，本次忽略「{level}」，由服务商决定')
            level = THINKING_LEVEL_DEFAULT
        style = caption_style(service, config['model'], config.get('thinking_style'))
        params = resolve_thinking_params(provider, config['model'], level=level, style=style,
                                         protocol='openai' if style == 'effort' else provider, disable_thinking=level == THINKING_LEVEL_OFF)
        if level != THINKING_LEVEL_DEFAULT and not params:
            print(f'{WARN_PREFIX} 当前风格没有「{level}」的可用参数，不能保证服务端执行该档位')
        advanced = not minimal and bool(service.get('enable_advanced_params'))
        limit = caption_limit(provider, config.get('max_tokens'), advanced, minimal)
        if not limit and (params.get('thinking') or {}).get('budget_tokens'):
            limit = resolve_max_tokens(config.get('max_tokens'), True)
        return cls(mode, level, params, limit,
                   advanced, service.get('filter_thinking_output', True), config.get('auto_unload', True),
                   _setting_bool(TIMING_SETTING), perf_counter())

    def report(self, request_id):
        if not self.timing:
            return
        now = perf_counter()
        parts = [f'图像反推 {request_id}', REQUEST_MODES[self.mode], f'图像 {self.image_time:.3f}s']
        if self.request_start:
            parts += [f'客户端 {self.client_time:.3f}s', f'请求 {now-self.request_start:.3f}s（{self.attempts} 次）']
            if self.first_text:
                parts.append(f'首段正文 {self.first_text-self.request_start:.3f}s')
        parts.append(f'本次调用共 {now-self.started:.3f}s')
        print('[PA] ' + ' | '.join(parts))
