"""OpenAI Responses 协议翻译；HTTP、SSE 拆行、重试和取消由 openai_base 负责。"""

import json
from typing import Optional
from urllib.parse import urlsplit


def _endpoint(raw_url: str, endpoint: str) -> str:
    url = (raw_url or '').strip()
    if not url:
        return ''
    pinned = url.endswith('#')
    parts = urlsplit(url.removesuffix('#'))
    path = parts.path.rstrip('/')
    if not path.endswith(endpoint) and not (pinned and endpoint == '/responses'):
        for suffix in ('/responses', '/chat/completions', '/models'):
            if path.endswith(suffix):
                path = path[:-len(suffix)].rstrip('/')
                break
        if not path and parts.hostname == 'api.openai.com':
            path = '/v1'
        path += endpoint
    # 查询参数（例如 api-version）必须留在路径后面，不能直接拼在 URL 末尾。
    return parts._replace(path=path, fragment='').geturl()


def parse_api_url(raw_url: str) -> str:
    return _endpoint(raw_url, '/responses')


def models_url(raw_url: str) -> str:
    return _endpoint(raw_url, '/models')


def _input_parts(content):
    for part in content if isinstance(content, list) else [content]:
        if isinstance(part, str):
            part = {'type': 'text', 'text': part}
        if not isinstance(part, dict):
            continue
        if part.get('type') == 'text' and part.get('text'):
            yield {'type': 'input_text', 'text': part['text']}
        elif part.get('type') == 'image_url':
            image = part.get('image_url')
            url = image.get('url') if isinstance(image, dict) else image
            if not isinstance(url, str) or not url:
                raise ValueError('Responses 图片缺少 image_url。')
            item = {'type': 'input_image', 'image_url': url}
            if isinstance(image, dict) and image.get('detail'):
                item['detail'] = image['detail']
            yield item


def build_payload(*, model, messages, temperature, top_p, max_tokens,
                  enable_advanced_params, thinking, stream=True, minimal=False) -> dict:
    """将 Chat 消息翻译为有序输入；仅发送 Responses 支持的字段。"""
    instructions, inputs = [], []
    for message in messages:
        role = message.get('role')
        parts = list(_input_parts(message.get('content')))
        if role == 'system':
            instructions.extend(p['text'] for p in parts if p['type'] == 'input_text')
        elif parts:
            inputs.append({'role': role, 'content': parts})

    body = {'model': model, 'input': inputs, 'stream': stream, 'store': False}
    if instructions:
        body['instructions'] = '\n\n'.join(instructions)
    if minimal:
        return body
    if max_tokens is not None:
        body['max_output_tokens'] = int(max_tokens)
    if enable_advanced_params:
        if temperature is not None:
            body['temperature'] = float(temperature)
        if top_p is not None:
            body['top_p'] = float(top_p)
    reasoning = thinking.get('reasoning') if isinstance(thinking, dict) else None
    if isinstance(reasoning, dict) and reasoning:
        body['reasoning'] = dict(reasoning)
    return body


def filter_payload(payload: dict, level: int) -> dict:
    """参数降级不改变输入、服务端存储选项和用户指定的输出上限。"""
    body = payload.copy()
    if level >= 1:
        body.pop('temperature', None)
        body.pop('top_p', None)
    if level >= 2:
        body.pop('reasoning', None)
    return body


def _failure(error) -> dict:
    # 代理可能在 message / code 中回显整个输入、图片或密钥；只返回固定诊断。
    if isinstance(error, dict):
        fields = (error.get(k) for k in ('code', 'type', 'message'))
        error = ' '.join(v for v in fields if isinstance(v, str))
    detail = error.lower() if isinstance(error, str) else ''
    for code in ('invalid_api_key', 'authentication_error', 'permission_denied',
                 'insufficient_quota', 'rate_limit_exceeded', 'model_not_found',
                 'context_length_exceeded', 'content_filter', 'server_error'):
        if code in detail:
            return {'error': f'Responses 请求失败：{code}'}
    if any(k in detail for k in ('api key', 'unauthorized', 'authorization', 'invalid token')):
        return {'error': 'Responses 认证失败，请检查 API Key。'}
    if any(k in detail for k in ('unsupported', 'invalid parameter', 'invalid_request',
                                 'unknown field', 'extra inputs', 'not supported', 'unrecognized',
                                 'unexpected', 'disallowed', 'does not support')):
        return {'error': 'Responses 参数不兼容（invalid_request），请检查模型与参数设置。'}
    return {'error': 'Responses 请求失败，请检查服务状态与模型配置。'}


def _stop(response: dict, status: str) -> dict:
    details = response.get('incomplete_details')
    reason = details.get('reason') if isinstance(details, dict) else None
    if reason in ('max_output_tokens', 'content_filter'):
        return {'stop_reason': reason}
    return {'stop_reason': status if status in ('cancelled', 'in_progress', 'queued') else 'incomplete'}


def _suffix(text: str, emitted: str) -> str:
    # 只可追加，不能修订已交给 stream_callback 的内容；冲突快照不能当作成功。
    if not isinstance(text, str) or not text.startswith(emitted):
        raise ValueError('inconsistent snapshot')
    return text[len(emitted):]


class ResponsesParser:
    """每次请求独立使用。单段 done 不是终止事件，只有完整响应才置 complete。"""

    def __init__(self):
        # 同一段可依次出现 delta、done、completed；不同段即使文本相同也须保留。
        self._parts = {'content': {}, 'reasoning': {}}
        self._finished = False

    def _text(self, event: dict, field: str) -> Optional[dict]:
        index = 'content_index' if field == 'content' else 'summary_index'
        key = (event.get('output_index', 0), event.get(index, 0))
        if any(type(n) is not int or n < 0 for n in key):
            raise ValueError('invalid index')
        parts = self._parts[field]
        if parts and key < next(reversed(parts)):
            raise ValueError('out-of-order text')
        chunks = parts.setdefault(key, [])
        if event['type'].endswith('.done'):
            delta = _suffix(event.get('text'), ''.join(chunks))
        else:
            delta = event.get('delta')
            if not isinstance(delta, str):
                raise ValueError('invalid delta')
        if delta:
            chunks.append(delta)
            return {field: delta}
        return None

    def _complete(self, response: dict) -> dict:
        status = response.get('status', 'completed')
        if status == 'failed' or response.get('error') is not None:
            return _failure(response.get('error'))
        if status != 'completed' or response.get('incomplete_details') is not None:
            return _stop(response, status)

        output = response.get('output', [])
        if not isinstance(output, list):
            raise ValueError('invalid output')
        texts = {'content': [], 'reasoning': []}
        for item in output:
            if not isinstance(item, dict) or not isinstance(item.get('type'), str):
                raise ValueError('invalid output item')
            if item['type'] == 'message':
                if item.get('status', 'completed') != 'completed':
                    return _stop(item, item['status'])
                parts, kind, field = item.get('content'), 'output_text', 'content'
            elif item['type'] == 'reasoning':
                # 不读取 reasoning.content、encrypted_content 或工具调用参数。
                parts, kind, field = item.get('summary', []), 'summary_text', 'reasoning'
            else:
                continue
            if not isinstance(parts, list):
                raise ValueError('invalid parts')
            for part in parts:
                if not isinstance(part, dict) or not isinstance(part.get('type'), str):
                    raise ValueError('invalid part')
                if part['type'] == 'refusal':
                    return {'stop_reason': 'refusal'}
                if part['type'] == kind:
                    texts[field].append(part.get('text'))

        # 部分兼容服务只提供 SDK 风格的 output_text，不能与 output 重复拼接。
        if not texts['content'] and 'output_text' in response:
            texts['content'].append(response['output_text'])
        result = {'complete': True}
        for field, parts in texts.items():
            if not parts:
                continue
            emitted = ''.join(c for chunks in self._parts[field].values() for c in chunks)
            tail = _suffix(''.join(parts), emitted)
            if tail:
                result[field] = tail
        if not texts['content'] and not any(self._parts['content'].values()):
            return {'error': 'Responses 未返回有效正文。'}
        self._finished = True
        return result

    def feed(self, line: str) -> Optional[dict]:
        """接受一条已剥离 data: 的 SSE JSON 或一份完整 JSON，返回本次新增内容。"""
        if self._finished:
            return None
        try:
            event = json.loads(line)
            if not isinstance(event, dict):
                raise ValueError('invalid event')
            kind = event.get('type', '')
            if not isinstance(kind, str):
                raise ValueError('invalid type')
            if kind in ('error', 'response.error') or event.get('error') is not None:
                return _failure(event.get('error') or event)
            if kind in ('response.failed', 'response.incomplete', 'response.cancelled'):
                response = event.get('response') or event
                if not isinstance(response, dict):
                    raise ValueError('invalid response')
                if kind == 'response.failed':
                    return _failure(response.get('error') or response)
                return _stop(response, kind.split('.')[1])
            if kind in ('response.refusal.delta', 'response.refusal.done'):
                return {'stop_reason': 'refusal'}
            if kind in ('response.content_part.added', 'response.content_part.done'):
                part = event.get('part')
                if isinstance(part, dict) and part.get('type') == 'refusal':
                    return {'stop_reason': 'refusal'}
                return None
            if kind in ('response.output_text.delta', 'response.output_text.done'):
                return self._text(event, 'content')
            if kind in ('response.reasoning_summary_text.delta', 'response.reasoning_summary_text.done'):
                return self._text(event, 'reasoning')
            if kind == 'response.completed':
                response = event.get('response', {})
                if not isinstance(response, dict):
                    raise ValueError('invalid response')
                return self._complete(response)
            if kind.startswith('response.'):
                return None  # 生命周期、工具和其他非文本事件
            if 'output' in event or 'output_text' in event or 'status' in event:
                return self._complete(event)
        except (ValueError, TypeError, RecursionError):
            pass
        return {'error': 'Responses 响应数据损坏或协议不匹配，未输出不完整的结果。'}
