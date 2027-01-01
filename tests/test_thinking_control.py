"""Offline tests for the thinking registry; no ComfyUI, config, API, or network."""
from importlib.util import module_from_spec, spec_from_file_location
import unittest
from copy import deepcopy
from unittest.mock import patch
from pathlib import Path

spec = spec_from_file_location('styles', Path(__file__).resolve().parents[1] / 'services' / 'thinking_control.py')
t = module_from_spec(spec)
spec.loader.exec_module(t)
default, off, low, med, high, xhigh, mx, ultra = t.THINKING_LEVELS


def svc(wire='openai_compatible', host='example.test'):
    return {'type': wire, 'base_url': 'https://' + host}


def params(wire, host, model, style='auto'):
    return t.thinking_preview(svc(wire, host), model, style)['preview']


class TestStyles(unittest.TestCase):
    def setUp(self):
        logger = patch.object(t, '_log_thinking_once', lambda *args: None)
        logger.start()
        self.addCleanup(logger.stop)

    def test_matrix(self):
        examples = [
            ('responses', 'api.openai.com', 'gpt-6.3-astra'),
            ('responses', 'relay.test', 'claude-opus-4-6'),
            ('responses', 'openrouter.ai', 'glm-5.4'),
            ('anthropic', 'api.deepseek.com/anthropic', 'claude-opus-4-7'),
            ('anthropic', 'api.anthropic.com', 'claude-opus-4-7'),
            ('gemini', 'generativelanguage.googleapis.com', 'gemini-4-neon'),
            ('gemini', 'relay.test', 'gemini-2.5-flash'),
            ('ollama', 'localhost:11434', 'gpt-oss:20b'),
            ('ollama', 'localhost:11434/v1', 'qwen3:4b'),
            ('openai_compatible', 'api.openai.com', 'gpt-5.4'),
            ('openai_compatible', 'api.deepseek.com', 'deepseek-v4-pro'),
            ('openai_compatible', 'api.z.ai', 'glm-5.3-flash'),
            ('openai_compatible', 'openrouter.ai/api/v1', 'qwen/qwen3-235b'),
            ('openai_compatible', 'api.siliconflow.cn', 'DeepSeek-AI/DeepSeek-V4'),
            ('openai_compatible', 'example.test', 'gemini-4-argon'),
        ]
        total = 0
        for wire, host, model in examples:
            service = svc(wire, host)
            auto = t.thinking_preview(service, model, 'auto')
            choices = [item['id'] for item in auto['options']]
            self.assertTrue({'auto', 'none', 'custom'} <= set(choices))
            custom = auto['example']
            self.assertEqual(len(custom), 2)
            self.assertTrue(t.validate_custom_thinking(custom))
            for choice in choices:
                record = {'name': model, 'thinking_style': choice, 'thinking_custom': custom}
                service['llm_models'] = [record]
                original = deepcopy(service)
                result = t.thinking_preview(service, model, choice, custom)
                self.assertIn(result['style'], choices)
                self.assertEqual(list(result['preview']), t.THINKING_LEVELS)
                self.assertEqual(list(result['diagnostics']), t.THINKING_LEVELS)
                self.assertTrue(all(result['diagnostics'].values()))
                self.assertTrue(t.validate_custom_thinking(result['preview']))
                for level, fields in result['preview'].items():
                    self.assertEqual(fields, t.model_thinking_params(service, model, level, choice, custom))
                    self.assertEqual(fields, t.service_thinking(service, model, 'llm', level)[1])
                    if choice == 'none' or level == default:
                        self.assertEqual(fields, {})
                    if choice == 'custom':
                        self.assertEqual(fields, custom.get(level, {}))
                    total += 1
                self.assertEqual(service, original)
        self.assertEqual(total, 1144)

    def test_chat_responses(self):
        for host in ['api.openai.com.example.com', 'example.com/api.deepseek.com', 'api.openai.com@other.test', 'relay.test']:
            for name in ['claude-opus-4-7', 'deepseek-v4', 'gemini-4', 'glm-5.3', 'qwen3', 'gpt-6.3-astra']:
                seen = t.thinking_preview(svc('openai', host), name, 'auto')
                self.assertEqual(seen['preview'][ultra], {'reasoning_effort': 'ultra'})
                self.assertIn('第三方', seen['diagnostics'][ultra])
                self.assertEqual(params('responses', host, name)[ultra], {'reasoning': {'effort': 'ultra'}})
        seen = t.thinking_preview(svc('responses', 'api.openai.com'), 'gpt-6.3-astra', 'auto')
        self.assertEqual(seen['preview'][off], {'reasoning': {'effort': 'none'}})
        self.assertIn('超出', seen['diagnostics'][off])
        self.assertIn('超出', seen['diagnostics'][ultra])
        self.assertNotIn('effort', [x['id'] for x in seen['options']])
        self.assertEqual(params('openai','openrouter.ai', 'test')[ultra], {'reasoning': {'effort': 'max'}})

    def test_deepseek(self):
        chat = params('openai', 'api.deepseek.com', 'deepseek-flash')
        messages = params('anthropic', 'api.deepseek.com/anthropic', 'claude-opus-4-7')
        for level, effort in zip(t.THINKING_LEVELS[2:], ['low','high','high','high','max','max']):
            self.assertEqual(chat[level], {'thinking': {'type': 'enabled'}, 'reasoning_effort': effort})
            self.assertEqual(messages[level], {'thinking': {'type': 'enabled'}, 'output_config': {'effort': effort}})
        self.assertEqual(messages[off], {'thinking': {'type':'disabled'}})

    def test_gpt54_official_only(self):
        for wire in ('openai','responses'):
            for name in ('gpt-5.4','gpt-5.4-2026-03-05'):
                official = t.thinking_preview(svc(wire,'api.openai.com'), name, 'auto')
                proxy = t.thinking_preview(svc(wire), name, 'auto')
                self.assertEqual(official['preview'], proxy['preview'])
                for level in (mx,ultra):
                    self.assertIn('超出', official['diagnostics'][level])
                    self.assertIn('第三方', proxy['diagnostics'][level])
                for level in (off,low,med,high,xhigh):
                    self.assertNotIn('超出', official['diagnostics'][level])
            self.assertNotIn('超出', t.thinking_preview(svc(wire,'api.openai.com'),'gpt-5.4-relay','auto')['diagnostics'][mx])

    def test_claude(self):
        def get(model, style='auto'):
            return params('anthropic','api.anthropic.com','claude-'+model, style)
        self.assertEqual(get('sonnet-4-5')[low], {'thinking': {'type':'enabled','budget_tokens':1024}})
        self.assertEqual(get('sonnet-4-6')[xhigh]['output_config']['effort'], 'high')
        self.assertEqual(get('sonnet-4-6')[mx]['output_config']['effort'], 'max')
        for name in ('opus-4-7', 'opus-4.8', 'opus-5', 'sonnet-5', 'haiku-5-5'):
            self.assertEqual(get(name)[xhigh], {'thinking':{'type':'adaptive'}, 'output_config':{'effort':'xhigh'}})
            self.assertEqual(get(name)[off], {'thinking':{'type':'disabled'}})
        for name in ('mythos-5-2','mythos-preview', 'fable-5', 'opus-5-5','sonnet-5.6'):
            self.assertEqual(get(name)[off], {})
            self.assertEqual(get(name)[ultra]['output_config']['effort'], 'max')
        self.assertEqual(get('opus-4-8','anthropic_budget')[high]['thinking']['budget_tokens'],8192)

    def test_google(self):
        def get(name, level):
            return params('gemini','generativelanguage.googleapis.com','gemini-'+name)[level]
        self.assertEqual(get('2.5-pro',off),{})
        self.assertEqual(get('2.5-flash',off), {'thinkingConfig':{'thinkingBudget':0}})
        self.assertEqual(get('2.5-pro',ultra), {'thinkingConfig':{'thinkingBudget':32768}})
        for name in ('3-pro','3.1-pro','3.1-flash-image','3.1-flash-lite-image','4-argon','4-carbon','4-neon','4-hydrogen'):
            self.assertEqual(get(name,off),{})
            strength = 'XHIGH' if name in ('4-neon','4-hydrogen') else 'HIGH'
            self.assertEqual(get(name,ultra), {'thinkingConfig':{'thinkingLevel':strength}})
        self.assertEqual(get('3.1-flash-lite-image',med),{'thinkingConfig':{'thinkingLevel':'MINIMAL'}})

    def test_glm_and_others(self):
        for name in ('glm-5.3','glm-5.3-flash','glm-5.4'):
            glm = params('openai','api.z.ai', name)
            self.assertEqual(glm[off],{})
            self.assertEqual(glm[low]['reasoning_effort'],'low')
            self.assertEqual(glm[med]['reasoning_effort'],'high')
            self.assertEqual(glm[xhigh]['reasoning_effort'],'max')
        self.assertEqual(params('openai','open.bigmodel.cn','GLM-5.2')[low]['reasoning_effort'],'high')
        self.assertEqual(params('openai','api.z.ai','glm-4.7')[high], {'thinking':{'type':'enabled'}})
        self.assertEqual(params('openai','api.siliconflow.cn','deepseek-v4')[xhigh]['reasoning_effort'],'max')
        self.assertEqual(params('openai','dashscope.aliyuncs.com','qwen3')[med], {'enable_thinking':True})
        self.assertEqual(params('openai','relay.test','qwen3','qwen_budget')[med], {'enable_thinking':True,'thinking_budget':4096})
        self.assertEqual(params('ollama','localhost:11434','gpt-oss:20b')[off],{'think':'low'})
        self.assertEqual(params('ollama','localhost:11434/v1','gpt-oss:20b')[off],{'reasoning_effort':'none'})

    def test_validation(self):
        for bad in (None, [], 2, 'bad', {'low':{}}, {default:{'think':True}}, {med:[]}, {off:None}):
            self.assertFalse(t.validate_custom_thinking(bad))
        invalid = [{'thinking_budget': True}, {'thinking_budget':-1}, {'thinking_budget':1.5}, {'thinking_budget':2**100},
                   {'reasoning': {'effort': ['high']}}, {'reasoning_effort':'x'*10000}, {'enable_thinking':1},
                   {'thinking':{'type':'enabled','budget_tokens':True}}, {'think':1}, {'output_config':{'effort':'low'}},
                   {'thinkingConfig':{'thinkingBudget':False}}, {'thinking':{'type':'adaptive','budget_tokens':1024}},
                   {'thinkingConfig':{'thinkingBudget':0, 'thinkingLevel':'HIGH'}}, {'reasoning':{'enabled':1}}]
        for key in ('model','messages','headers','Authorization','stream','max_tokens','tools','__proto__','temperature','extra_body'):
            invalid += [{key:True}, {'thinking':{'type':'enabled', key:1}}, {'reasoning':{key:1}}, {'thinkingConfig':{key:1}}]
        for fields in invalid:
            custom = {med:fields, high:{'enable_thinking':True}}
            self.assertFalse(t.validate_custom_thinking(custom),repr(fields))
            self.assertEqual(t.model_thinking_params(svc(),'m',high,'custom',custom),{})

    def test_custom_wires(self):
        for fields, allowed in [({'reasoning_effort':'high'}, ('openai',)), ({'think':True}, ('ollama',)),
                ({'reasoning':{'effort':'low'}}, ('openai','responses')), ({'thinkingConfig':{'thinkingBudget':0}}, ('gemini',)),
                ({'thinking':{'type':'enabled'}, 'output_config':{'effort':'max'}}, ('anthropic','openai'))]:
            for wire in ('openai','responses','gemini','anthropic','ollama'):
                service = svc(wire)
                custom = {high:fields}
                self.assertEqual(t.validate_custom_for_service(service, custom), wire in allowed)
                result = t.thinking_preview(service,'m','custom',custom)
                self.assertEqual(result['preview'][high], fields if wire in allowed else {})
                if wire not in allowed:
                    self.assertIn('无效',result['diagnostics'][high])
                self.assertEqual(result['preview'][low],{})
        mixed = {high: {'reasoning_effort':'high'}, low: {'think':True}}
        self.assertTrue(t.validate_custom_thinking(mixed))
        self.assertFalse(t.validate_custom_for_service(svc(), mixed))
        self.assertEqual(t.model_thinking_params(svc(),'m',high,'custom',mixed),{})

    def test_model_records_and_toolbar(self):
        service = svc()
        name = 'qwen3'
        record = {'name': name, 'thinking_style':'custom', 'thinking_custom':{high:{'reasoning_effort':'medium'},off:{'reasoning_effort':'none'}},'thinking_levels':[high]}
        service.update(llm_models=[record], vlm_models=[{'name': name, 'thinking_style':'none'}])
        self.assertEqual(t.service_thinking(service,name,'llm',high),(False,{'reasoning_effort':'medium'}))
        self.assertEqual(t.service_thinking(service,name,'llm',off),(False,{}))
        self.assertEqual(t.service_thinking(service,name,'llm',None),(True,{'reasoning_effort':'none'}))
        self.assertEqual(t.service_thinking(service,name,'vlm',None),(False,{}))
        self.assertEqual(t.service_thinking(service,name,'vlm',high),(False,{}))
        self.assertEqual(t.service_thinking(svc(),name,'vlm',None),(True,{'enable_thinking':False}))
        self.assertEqual(t.service_thinking(svc(),name,'vlm',default),(False,{}))
        service['disable_thinking'] = False
        self.assertEqual(t.service_thinking(service,name,'llm',None),(False,{}))
        self.assertEqual(t.resolve_thinking_params('openai',name,True,high,None,'switch'),{'thinking':{'type':'enabled'}})


if __name__ == '__main__':
    unittest.main()
