"""离线协议样例；不导入 ComfyUI、用户设置或任何网络库。"""

import copy
import importlib.util
import json
import unittest
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / 'services' / 'responses_protocol.py'
spec = importlib.util.spec_from_file_location('responses_protocol', SOURCE)
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)


def build(**overrides):
    args = dict(model='mock', messages=[{'role': 'system', 'content': 'rules'},
                                       {'role': 'user', 'content': 'question'}],
                temperature=0, top_p=0.75, max_tokens=54321, enable_advanced_params=True,
                thinking={'reasoning': {'effort': 'high'}, 'enable_thinking': True,
                          'messages': 'not allowed', 'stream': False, 'store': True})
    return api.build_payload(**{**args, **overrides})


def message(*texts):
    return {'type': 'message', 'role': 'assistant', 'status': 'completed',
            'content': [{'type': 'output_text', 'text': t} for t in texts]}


def completed(*items):
    return {'type': 'response.completed', 'response': {'status': 'completed', 'output': list(items)}}


class RequestTests(unittest.TestCase):
    def test_paths(self):
        for url, root in [
            ('https://api.openai.com/', 'https://api.openai.com/v1'),
            ('https://api.openai.com/v1', 'https://api.openai.com/v1'),
            ('https://proxy.test/base/v2/', 'https://proxy.test/base/v2'),
            ('https://proxy.test/base/v1/responses/', 'https://proxy.test/base/v1'),
            (' https://proxy.test/v1/responses# ', 'https://proxy.test/v1'),
            ('https://proxy.test/v1/chat/completions', 'https://proxy.test/v1'),
            ('https://proxy.test/models', 'https://proxy.test'),
            ('http://localhost:9876', 'http://localhost:9876'),
        ]:
            with self.subTest(url=url):
                self.assertEqual(api.parse_api_url(url), root + '/responses')
                self.assertEqual(api.models_url(url), root + '/models')

    def test_pin_and_query(self):
        self.assertEqual(api.parse_api_url('https://proxy.test/route/#'), 'https://proxy.test/route')
        self.assertEqual(api.parse_api_url('https://proxy.test/route?q=a/b#'), 'https://proxy.test/route?q=a/b')
        base = 'https://proxy.test/base/v1'
        query = '?api-version=test&arg=a%2Fb'
        self.assertEqual(api.parse_api_url(base + query), base + '/responses' + query)
        self.assertEqual(api.models_url(base + '/responses/' + query + '#'), base + '/models' + query)
        self.assertEqual(api.parse_api_url('  '), '')

    def test_standard(self):
        self.assertEqual(build(), dict(model='mock', store=False, stream=True,
                                      instructions='rules', max_output_tokens=54321,
                                      input=[{'role': 'user', 'content': [{'type': 'input_text', 'text': 'question'}]}],
                                      temperature=0, top_p=0.75, reasoning={'effort': 'high'}))

    def test_multimodal(self):
        first, second = 'data:image/png;base64,YQ==', 'data:image/jpeg;base64,Yg=='
        messages = [{'role': 'system', 'content': [{'type': 'text', 'text': 'rule'}]},
                    {'role': 'system', 'content': 'next'},
                    {'role': 'user', 'content': [
                        {'type': 'image_url', 'image_url': {'url': first, 'detail': 'low'}},
                        {'type': 'text', 'text': ' 比较\n'},
                        {'type': 'image_url', 'image_url': second},
                        {'type': 'image_url', 'image_url': {'url': first}},
                    ]}]
        before = copy.deepcopy(messages)
        payload = build(messages=messages)
        self.assertEqual(messages, before)
        self.assertEqual(payload['instructions'], 'rule\n\nnext')
        self.assertEqual(payload['input'], [{'role': 'user', 'content': [
            {'type': 'input_image', 'image_url': first, 'detail': 'low'},
            {'type': 'input_text', 'text': ' 比较\n'},
            {'type': 'input_image', 'image_url': second},
            {'type': 'input_image', 'image_url': first},
        ]}])

    def test_minimal(self):
        payload = build(minimal=True, stream=False)
        self.assertEqual(set(payload), {'model', 'input', 'store', 'stream', 'instructions'})
        self.assertIs(payload['store'], False)
        self.assertIs(payload['stream'], False)

    def test_provider_limit(self):
        payload = build(max_tokens=None, enable_advanced_params=False, thinking={'reasoning_effort': 'high'})
        self.assertEqual(set(payload), {'model', 'input', 'store', 'stream', 'instructions'})
        for level in range(4):
            self.assertEqual(api.filter_payload(payload, level), payload)

    def test_retry_levels(self):
        payload = build()
        expected = copy.deepcopy(payload)
        self.assertEqual(api.filter_payload(payload, 0), expected)
        del expected['temperature'], expected['top_p']
        self.assertEqual(api.filter_payload(payload, 1), expected)
        del expected['reasoning']
        for level in (2, 3):
            self.assertEqual(api.filter_payload(payload, level), expected)
        self.assertEqual(payload, build())


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.parser = api.ResponsesParser()

    def feed(self, event):
        return self.parser.feed(json.dumps(event, ensure_ascii=False, indent=2))

    def test_json_output_order(self):
        raw = {'object': 'response', 'status': 'completed', 'output': [
            {'type': 'reasoning', 'summary': [{'type': 'summary_text', 'text': '摘要'}],
             'content': [{'type': 'output_text', 'text': 'hidden'}]},
            message('Hello', ' '), {'type': 'function_call', 'arguments': 'hidden'}, message('world'),
        ], 'output_text': 'duplicate'}
        self.assertEqual(self.feed(raw), {'content': 'Hello world', 'reasoning': '摘要', 'complete': True})

    def test_completed_only(self):
        self.assertEqual(self.feed(completed(message('a', 'a'), message('b'))), {'content': 'aab', 'complete': True})

    def test_no_double_emission(self):
        self.assertIsNone(self.feed({'type': 'response.created'}))
        for text in ('你', '好', '好', ' '):
            self.assertEqual(self.feed({'type': 'response.output_text.delta', 'delta': text}), {'content': text})
        done = {'type': 'response.output_text.done', 'text': '你好好 '}
        self.assertIsNone(self.feed(done))
        self.assertIsNone(self.feed(done))
        self.assertEqual(self.feed(completed(message('你好好 '))), {'complete': True})

    def test_done_is_not_completion(self):
        self.assertEqual(self.feed({'type': 'response.output_text.done', 'text': 'first'}), {'content': 'first'})
        self.assertEqual(self.feed({'type': 'response.incomplete', 'response': {
            'incomplete_details': {'reason': 'max_output_tokens'}}}), {'stop_reason': 'max_output_tokens'})

    def test_suffixes_and_repeated_parts(self):
        self.assertEqual(self.feed({'type': 'response.output_text.delta', 'delta': 'a'}), {'content': 'a'})
        self.assertEqual(self.feed({'type': 'response.output_text.done', 'text': 'ab'}), {'content': 'b'})
        self.assertEqual(self.feed({'type': 'response.output_text.done', 'text': 'ab', 'content_index': 1}), {'content': 'ab'})
        self.assertEqual(self.feed({'type': 'response.output_text.done', 'text': 'ab', 'output_index': 1}), {'content': 'ab'})
        self.assertEqual(self.feed(completed(message('ab', 'ab'), message('ab'), message('cd'))),
                         {'content': 'cd', 'complete': True})

    def test_reasoning_summary(self):
        self.assertIsNone(self.feed({'type': 'response.reasoning_text.delta', 'delta': 'raw'}))
        self.assertEqual(self.feed({'type': 'response.reasoning_summary_text.delta', 'delta': 'sum'}), {'reasoning': 'sum'})
        self.assertIsNone(self.feed({'type': 'response.reasoning_summary_text.done', 'text': 'sum'}))
        self.assertEqual(self.feed({'type': 'response.output_text.delta', 'delta': 'x', 'output_index': 1}), {'content': 'x'})
        self.assertEqual(self.feed(completed({'type': 'reasoning', 'summary': [{'type': 'summary_text', 'text': 'sum'}]},
                                             message('xy'))), {'content': 'y', 'complete': True})

    def test_stop_reasons(self):
        for event, reason in [
            ({'type': 'response.refusal.delta', 'delta': 'private'}, 'refusal'),
            ({'type': 'response.refusal.done', 'refusal': 'private'}, 'refusal'),
            ({'type': 'response.content_part.done', 'part': {'type': 'refusal', 'refusal': 'private'}}, 'refusal'),
            (completed({'type': 'message', 'content': [{'type': 'refusal', 'refusal': 'private'}]}), 'refusal'),
            ({'type': 'response.incomplete', 'response': {'status': 'incomplete'}}, 'incomplete'),
            ({'status': 'incomplete', 'incomplete_details': {'reason': 'content_filter'}}, 'content_filter'),
            ({'status': 'cancelled', 'output': [message('private')]}, 'cancelled'),
        ]:
            with self.subTest(event=event):
                self.setUp()
                self.assertEqual(self.feed(event), {'stop_reason': reason})

    def test_errors_redacted(self):
        for event in [
            {'type': 'response.failed', 'response': {'error': {'code': 'server_error', 'message': 'private'}}},
            {'type': 'error', 'message': 'private'},
            {'error': {'message': 'private', 'code': 'private'}},
            {'status': 'failed', 'output': [message('private')]},
        ]:
            self.setUp()
            response = self.feed(event)
            self.assertTrue(response['error'])
            self.assertNotIn('private', str(response))
        self.setUp()
        self.assertIn('invalid_request', self.feed({'type': 'error', 'message': 'unsupported parameter'})['error'])

    def test_invalid_json_and_shapes(self):
        for line in ('<html>', '{}', '[]', '{"truncated":', '{"choices":[]}',
                     '{"type":"response.output_text.delta","delta":false}',
                     '{"type":"response.output_text.done"}',
                     '{"type":"response.completed","response":[]}',
                     '{"output":[3]}', '{"output":[{"type":"message","content":5}]}',
                     json.dumps(completed(message(12)))):
            with self.subTest(line=line):
                self.assertTrue(api.ResponsesParser().feed(line)['error'])

    def test_conflicting_snapshot(self):
        self.feed({'type': 'response.output_text.delta', 'delta': 'a'})
        self.assertTrue(self.feed(completed(message('b')))['error'])

    def test_out_of_order(self):
        self.feed({'type': 'response.output_text.delta', 'delta': 'b', 'output_index': 2})
        self.assertTrue(self.feed({'type': 'response.output_text.delta', 'delta': 'a', 'output_index': 1})['error'])

    def test_reasoning_only(self):
        data = completed({'type': 'reasoning', 'summary': [{'type': 'summary_text', 'text': 'private'}]})
        result = self.feed(data)
        self.assertTrue(result['error'])
        self.assertNotIn('private', str(result))

    def test_split_points(self):
        text = '🪶\n白色羽毛，在风中飘落。'
        for first in range(len(text) + 1):
            for second in range(first, len(text) + 1):
                with self.subTest(first=first, second=second):
                    self.setUp()
                    results = [self.feed({'type': 'response.output_text.delta', 'delta': text[:first]}),
                               self.feed({'type': 'response.output_text.done', 'text': text[:second]}),
                               self.feed(completed(message(text)))]
                    self.assertEqual(''.join((r or {}).get('content', '') for r in results), text)
                    self.assertTrue(results[-1]['complete'])

    def test_replayed_final(self):
        final = completed(message('answer'))
        self.assertEqual(self.feed(final), {'content': 'answer', 'complete': True})
        self.assertFalse((self.feed(final) or {}).get('content'))


if __name__ == '__main__':
    unittest.main()
