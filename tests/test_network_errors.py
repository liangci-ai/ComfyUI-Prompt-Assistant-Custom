"""真实 HTTPX 异常与内存传输测试；不启动 ComfyUI、不读取用户配置、不发网络请求。"""

import asyncio
import importlib
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

try:
    import httpx
except ImportError:
    raise unittest.SkipTest('网络层测试需要安装插件依赖 httpx')


KEY = 'mock-private-credential'
URL = 'https://private.example/v1?key=private-query'
LEAK = f'{URL} Authorization: Bearer {KEY}'


class BrokenStream(httpx.AsyncByteStream):
    def __init__(self, partial=b''):
        self.partial = partial

    async def __aiter__(self):
        if self.partial:
            yield self.partial
        raise httpx.ReadError(LEAK)


class NetworkTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # 在隔离的包名下加载 services，跳过插件及 services 的初始化。
        modules = patch.dict(sys.modules)
        modules.start()
        self.addCleanup(modules.stop)
        for name in ('_pa', '_pa.services', '_pa.utils', '_pa.utils.common', '_pa.server', 'server'):
            sys.modules[name] = ModuleType(name)
        sys.modules['_pa.services'].__path__ = [str(Path(__file__).resolve().parents[1] / 'services')]
        common = sys.modules['_pa.utils.common']
        for symbol in ('log_complete log_error PREFIX PROCESS_PREFIX WARN_PREFIX ERROR_PREFIX '
                       'format_elapsed_time TASK_IMAGE_CAPTION TASK_VIDEO_CAPTION TASK_TRANSLATE').split():
            setattr(common, symbol, symbol)
        common.format_api_error = lambda e, provider: f'{provider}: {e}'
        common._is_auth_error = lambda text: 'invalid key' in text or 'api key' in text
        common.BAIDU_ERROR_CODE_MESSAGES = {'54001': '签名错误'}
        common.ProgressBar = MagicMock()
        self.progress = common.ProgressBar.return_value
        self.progress._closed = False
        sys.modules['_pa.server'].is_streaming_progress_enabled = lambda: False
        sys.modules['server'].PromptServer = SimpleNamespace(instance=SimpleNamespace(execution_interrupted=False))
        self.base = importlib.import_module('_pa.services.openai_base')
        self.base._comfy_user_settings = lambda: {}
        self.ollama = importlib.import_module('_pa.services.ollama_native').OllamaNativeAdapter
        self.models = importlib.import_module('_pa.services.model_list')
        self.baidu = importlib.import_module('_pa.services.baidu').BaiduTranslateService
        self.errors = importlib.import_module('_pa.services.network_errors')

    def check_failure(self, result, hint):
        self.assertFalse(result['success'])
        self.assertIn(hint, result['error'])
        for secret in (KEY, 'private-query', 'private.example'):
            self.assertNotIn(secret, str(result))
            self.assertNotIn(secret, str(self.progress.error.call_args_list))

    async def request(self, protocol, *responses, **kwargs):
        self.sent = []

        def handler(request):
            self.sent.append(json.loads(request.content))
            response = responses[len(self.sent) - 1]
            if isinstance(response, BaseException):
                raise response
            return response

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False) as client:
            with patch.object(self.base.HTTPClientPool, 'get_client', return_value=client):
                if protocol == 'ollama':
                    return await self.ollama.stream_chat(
                        model='mock', native_base=URL, payload={'model': 'mock', 'think': True},
                        timeout=1, pbar=self.progress, **kwargs)
                return await self.base.OpenAICompatibleService._http_request_chat_completions(
                    base_url=URL, api_key=KEY, model='mock', messages=[{'role': 'user', 'content': 'x'}],
                    protocol=protocol, enable_advanced_params=True, **kwargs)

    def test_exception_categories(self):
        wrapped = httpx.ConnectError('All connection attempts failed')
        wrapped.__cause__ = ConnectionRefusedError(LEAK)
        for error, hint in [
            (httpx.ConnectTimeout(''), '连接超时'), (httpx.ReadTimeout(''), '读取响应超时'),
            (httpx.WriteTimeout(''), '发送请求超时'), (httpx.PoolTimeout(''), '等待可用连接超时'),
            (TimeoutError(), '网络请求超时'), (wrapped, '拒绝连接'),
            (httpx.ConnectError('[WinError 10061] ' + LEAK), '拒绝连接'),
            (httpx.ConnectError(LEAK), '无法连接'), (httpx.ProxyError(LEAK), '代理'),
            (httpx.RemoteProtocolError(LEAK), '中断'), (ConnectionResetError(), '中断'),
            (httpx.InvalidURL(LEAK), '地址无效'), (ValueError(LEAK), 'ValueError'),
        ]:
            with self.subTest(error=type(error)):
                detail = self.errors.network_error(error)
                self.check_failure({'success': False, 'error': detail}, hint)

    async def test_connect_and_read_timeouts_do_not_retry(self):
        for protocol in ('openai', 'responses', 'anthropic', 'gemini', 'ollama'):
            for exc, hint in [(httpx.ConnectTimeout(''), '连接超时'), (httpx.ReadTimeout(LEAK), '读取响应超时'),
                              (httpx.ConnectError('Connection refused'), '拒绝连接')]:
                with self.subTest(protocol=protocol, hint=hint):
                    result = await self.request(protocol, exc)
                    self.check_failure(result, hint)
                    self.progress.error.assert_called_with(result['error'])
                    self.assertEqual(len(self.sent), 1)
                    if protocol == 'ollama' and hint == '拒绝连接':
                        self.assertIn('Ollama 已启动', result['error'])

    async def test_midstream_and_json_read_failure(self):
        for protocol, partial in [
            ('openai', b'data: {"choices":[{"delta":{"content":"partial"}}]}\n'),
            ('responses', b'data: {"type":"response.output_text.delta","delta":"partial"}\n'),
            ('anthropic', b'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"partial"}}\n'),
            ('gemini', b'data: {"candidates":[{"content":{"parts":[{"text":"partial"}]}}]}\n'),
            ('ollama', b'{"message":{"content":"partial"}}\n'),
        ]:
            with self.subTest(protocol=protocol):
                response = httpx.Response(200, stream=BrokenStream(partial))
                result = await self.request(protocol, response)
                self.check_failure(result, '中断')
                self.assertNotIn('content', result)
                self.assertEqual(len(self.sent), 1)
        for protocol in ('openai', 'responses'):
            response = httpx.Response(200, headers={'content-type': 'application/json'}, stream=BrokenStream())
            result = await self.request(protocol, response, responses_stream=False)
            self.check_failure(result, '中断')

    async def test_user_cancellation(self):
        for protocol in ('openai', 'ollama'):
            result = await self.request(protocol, asyncio.CancelledError())
            self.assertTrue(result['interrupted'])
            self.progress.cancel.assert_called()
            event = asyncio.Event()
            event.set()
            result = await self.request(protocol, cancel_event=event)
            self.assertTrue(result['interrupted'])
            self.assertFalse(self.sent)
        self.progress.error.assert_not_called()

    async def test_status_and_stream_error_details(self):
        for protocol in ('openai', 'ollama', 'anthropic', 'gemini'):
            for response in [httpx.Response(500, json={'error': {'message': 'busy ' + LEAK}}),
                             httpx.Response(200, text=json.dumps({'error': {'message': 'busy ' + LEAK}}) + '\n')]:
                with self.subTest(protocol=protocol):
                    self.check_failure(await self.request(protocol, response), 'busy')
        self.check_failure(await self.request('openai', httpx.Response(401, text=LEAK)), 'API Key')
        self.check_failure(await self.request('gemini', httpx.Response(200, json={'promptFeedback': {'blockReason': 'SAFETY'}})), '安全策略')
        self.check_failure(await self.request('ollama', httpx.Response(200, json={'done': True, 'done_reason': 'length'})), '截断')

    async def test_empty_response_and_reasoning_retry(self):
        for protocol in ('openai', 'responses', 'gemini', 'anthropic', 'ollama'):
            result = await self.request(protocol, httpx.Response(200, content=b''))
            self.check_failure(result, '空内容' if protocol == 'ollama' else '正文')
            self.assertEqual(len(self.sent), 1)
        reasoning = {'message': {'thinking': 'analysis'}, 'done': True}
        result = await self.request('ollama', httpx.Response(200, json=reasoning), httpx.Response(200, json=reasoning))
        self.check_failure(result, '仅返回思考')
        self.assertEqual([p['think'] for p in self.sent], [True, False])

    async def test_parameter_fallback_is_preserved(self):
        ok = httpx.Response(200, json={'choices': [{'message': {'content': 'ok'}}]})
        result = await self.request('openai', httpx.Response(400, json={'error': 'unsupported thinking'}),
                                    httpx.Response(200, text='data: {"error":"unsupported temperature"}\n'),
                                    ok, thinking_extra={'enable_thinking': True})
        self.assertEqual(result, {'success': True, 'content': 'ok'})
        self.assertEqual([('enable_thinking' in p, 'temperature' in p) for p in self.sent],
                         [(True, True), (False, True), (False, False)])
        result = await self.request('ollama', httpx.Response(400, json={'error': 'unsupported think'}),
                                    httpx.Response(200, json={'message': {'content': 'ok'}, 'done': True}))
        self.assertTrue(result['success'])
        self.assertEqual(['think' in p for p in self.sent], [True, False])

    def test_models(self):
        for protocol in ('openai_compatible', 'responses', 'anthropic', 'gemini', 'ollama'):
            with self.subTest(protocol=protocol), patch.object(httpx, 'get', side_effect=httpx.ReadTimeout(LEAK)), \
                    patch.object(httpx.Client, 'get', side_effect=httpx.ReadTimeout(LEAK)):
                self.check_failure(self.models.get_models_from_service(URL, KEY, protocol), '读取响应超时')

    async def test_baidu(self):
        for response, hint in [(httpx.ReadTimeout(LEAK), '读取响应超时'), (httpx.Response(200, content=b''), '空内容'),
                               (httpx.Response(200, json={'error_code': '54001'}), '签名错误')]:
            client = SimpleNamespace(post=AsyncMock(side_effect=[response]))
            with self.assertRaisesRegex(Exception, hint) as error:
                await self.baidu.translate_chunk(client, 'text', 'id', KEY, 'en', 'zh')
            self.assertNotIn(KEY, str(error.exception))


if __name__ == '__main__':
    unittest.main()
