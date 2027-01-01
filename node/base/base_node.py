"""
节点抽象基类
提供所有节点的通用基础能力，包括线程管理、中断检测、Provider 配置等

V3 迁移说明：
    所有原实例方法（self）均已转换为类方法（cls），以适配 V3 execute 必须为 @classmethod 的要求。
"""

import asyncio
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple

from comfy.model_management import InterruptProcessingException

from ...utils.common import PREFIX as LOG_PREFIX, REQUEST_PREFIX, PROCESS_PREFIX


class BaseNode:
    """
    所有节点的抽象基类（V3 Mixin 版本）

    提供通用功能：
    - 线程执行与中断管理
    - Provider 配置覆盖
    - 规则模板获取

    V3 注意：所有方法均为 @classmethod，可在 V3 的 execute(cls, ...) 中直接以 cls.method() 调用。
    """

    # 子类可根据需要覆盖这些常量
    LOG_PREFIX = LOG_PREFIX
    REQUEST_PREFIX = REQUEST_PREFIX
    PROCESS_PREFIX = PROCESS_PREFIX

    @staticmethod
    def _match_service_model(value, kind):
        """按完整选项匹配，服务名和模型名都可能含 /；兼容旧的服务 ID 和无模型选项。"""
        from ...config_manager import config_manager

        if not value:
            return None, None
        services = config_manager.get_all_services()
        for field in ('name', 'id'):
            for service in services:
                label = service.get(field)
                if not label:
                    continue
                for model in service.get(kind + '_models') or []:
                    name = model.get('name')
                    if name and value == f'{label}/{name}':
                        return service.get('id'), name
        for field in ('name', 'id'):
            for service in services:
                if value == service.get(field):
                    return service.get('id'), None
        return None, None

    @staticmethod
    def _selected_model(service, kind, name):
        models = service.get(kind + '_models') or []
        if name:
            # 只有旧工作流未指定模型时才允许回退，不能把请求静默发给别的模型。
            return next((m for m in models if m.get('name') == name), None)
        return next((m for m in models if m.get('is_default')), models[0] if models else None)

    @classmethod
    def _model_fingerprint(cls, value, kind):
        """仅比较影响请求的配置，不把凭据放进缓存键。连线输入在指纹阶段为 None。"""
        from ...config_manager import config_manager

        service_keys = ('id', 'name', 'type', 'base_url', 'enable_advanced_params',
                        'filter_thinking_output', 'disable_thinking', 'thinking_style',
                        'responses_stream', 'requires_api_key', 'api_key_required', 'auth_required')
        model_keys = ('name', 'is_default', 'temperature', 'top_p', 'max_tokens', 'max_tokens_mode',
                      'thinking_style', 'thinking_levels', 'thinking_custom')
        service_id, model_name = cls.parse_service_model(value)
        if value:
            if not service_id or service_id == 'baidu':
                return service_id
            services = [config_manager.get_service(service_id)]
        else:
            services = config_manager.get_all_services()
        settings = []
        for service in services:
            if not service:
                continue
            models = ([cls._selected_model(service, kind, model_name)] if value
                      else service.get(kind + '_models') or [])
            settings.append((tuple(service.get(k) for k in service_keys), bool(service.get('api_key')),
                             [tuple(m.get(k) for k in model_keys) for m in models if m]))
        return hash(repr(settings))

    @staticmethod
    def _rule_entry(rules, rule):
        """先匹配节点下拉框的完整显示名，再兼容旧工作流的短名称/键名。"""
        for key, entry in rules.items():
            name, category = entry.get('name', key), entry.get('category')
            if (f'{category}/{name}' if category else name) == rule and 'node' in entry.get('showIn', ['node']):
                return entry
        for key, entry in rules.items():
            if rule in (key, entry.get('name')):
                return entry
        return {}

    @classmethod
    def _rule_fingerprint(cls, kind, rule=None):
        from ...config_manager import config_manager

        prompts = config_manager.get_system_prompts() or {}
        rules = prompts.get(kind + '_prompts') or {}
        if kind == 'translate':
            active = (prompts.get('active_prompts') or {}).get('translate', 'ZH')
            entry = rules.get(active) or next(iter(rules.values()), {})
        elif rule is None:
            return hash(repr(rules))  # 连线输入：执行前尚不知道会选中哪一项
        else:
            entry = cls._rule_entry(rules, rule)
        return hash((entry.get('role'), entry.get('content')))

    @classmethod
    def _run_thread_with_interrupt(
        cls,
        target_func: Callable,
        args: Tuple,
        task_name: str = "任务"
    ) -> Dict[str, Any]:
        """
        在独立线程中运行任务，并支持中断检测

        参数：
            target_func: 要在线程中执行的函数
            args: 传递给函数的参数元组
            task_name: 任务名称（已废弃，保留参数以兼容旧代码）

        返回：
            result_container 中的 'result' 字段内容

        异常：
            InterruptProcessingException: 当检测到用户中断时
        """
        result_container = {}

        # 启动线程
        thread = threading.Thread(target=target_func, args=args)
        thread.start()

        # 等待完成，同时检查中断
        while thread.is_alive():
            try:
                import nodes
                nodes.before_node_execution()
            except Exception:
                # 检测到中断，立即抛出异常
                raise InterruptProcessingException()
            time.sleep(0.1)

        return result_container.get('result')

    @classmethod
    def _run_async_in_thread(
        cls,
        async_func: Callable,
        result_container: Dict[str, Any],
        *args,
        **kwargs
    ) -> None:
        """
        在独立线程中运行异步任务的辅助方法

        这个方法会：
        1. 创建新的事件循环
        2. 运行异步函数
        3. 将结果存入 result_container
        4. 正确处理中断异常

        参数：
            async_func: 异步函数
            result_container: 结果容器字典
            *args, **kwargs: 传递给 async_func 的参数

        结果：
            result_container['result'] = 函数返回值或错误信息
        """
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            result = loop.run_until_complete(async_func(*args, **kwargs))
            result_container['result'] = result
        except (asyncio.CancelledError, KeyboardInterrupt):
            # 捕获中断异常，不格式化错误
            print(f"{cls.LOG_PREFIX} 检测到异步任务被取消")
            result_container['result'] = {"success": False, "error": "任务被中断"}
        except Exception as e:
            # 捕获其他异常，让子类处理格式化
            result_container['result'] = {"success": False, "error": str(e)}
        finally:
            loop.close()

    @classmethod
    def _execute_with_interrupt(
        cls,
        thread_func: Callable,
        thread_args: Tuple,
        cancel_event: Optional[Any] = None
    ) -> Any:
        """
        执行带中断检测的线程任务（通用封装）

        参数：
            thread_func: 线程中执行的函数（通常是包含异步逻辑的函数）
            thread_args: 传递给 thread_func 的参数
            cancel_event: 可选的取消事件，用于通知异步任务中断

        返回：
            result_container['result'] 的内容

        异常：
            InterruptProcessingException: 当检测到用户中断时
        """
        result_container = {}

        # 如果提供了 cancel_event，将其传递给 thread_func
        if cancel_event is not None:
            thread = threading.Thread(
                target=thread_func,
                args=(result_container, cancel_event) + thread_args
            )
        else:
            thread = threading.Thread(
                target=thread_func,
                args=(result_container,) + thread_args
            )
        thread.start()

        # 等待完成，同时检查中断
        while thread.is_alive():
            is_interrupted = False
            try:
                import nodes
                nodes.before_node_execution()

                # 双重检查：额外检查 PromptServer 的全局中断状态
                # 某些情况下 nodes.before_node_execution() 可能不会抛出异常
                from server import PromptServer
                if (hasattr(PromptServer.instance, 'execution_interrupted')
                        and PromptServer.instance.execution_interrupted):
                    is_interrupted = True
            except Exception:
                is_interrupted = True

            if is_interrupted:
                # 检测到中断，设置取消事件（如果提供）
                if cancel_event is not None:
                    try:
                        cancel_event.set()
                    except Exception:
                        pass
                raise InterruptProcessingException()
            time.sleep(0.1)

        return result_container.get('result')

    @classmethod
    def _override_ollama_config(
        cls,
        provider_config: Dict[str, Any],
        auto_unload: bool
    ) -> Dict[str, Any]:
        """
        覆盖 Ollama 配置中的 auto_unload 参数

        参数：
            provider_config: 原始 Provider 配置
            auto_unload: 节点级别的自动释放设置

        返回：
            新的配置字典（不修改原始配置）
        """
        config_copy = provider_config.copy()
        config_copy['auto_unload'] = auto_unload
        return config_copy

    @classmethod
    def _service_requires_api_key(cls, service: Optional[Dict[str, Any]]) -> bool:
        """
        Decide whether a node should block execution before calling the service
        because the API key is missing.
        """
        if not service:
            return True

        service_type = str(service.get('type', '') or '').strip().lower()
        if service_type == 'ollama':
            return False

        for key in ('requires_api_key', 'api_key_required', 'auth_required'):
            if service.get(key) is False:
                return False

        base_url = str(service.get('base_url', '') or '').strip().lower()
        local_hosts = ('localhost', '127.0.0.1', '0.0.0.0', '[::1]', '::1')
        if any(host in base_url for host in local_hosts):
            return False

        return True

    @classmethod
    def _get_prompt_template(
        cls,
        template_name: str,
        prompt_type: str,
        use_temp_rule: bool,
        temp_rule_content: str,
        default_content: str
    ) -> Tuple[str, str]:
        """
        获取提示词模板内容

        参数：
            template_name: 模板名称
            prompt_type: 模板类型（'expand_prompts', 'vision_prompts' 等）
            use_temp_rule: 是否使用临时规则
            temp_rule_content: 临时规则内容
            default_content: 默认提示词内容

        返回：
            (prompt_content, rule_name) 元组
        """
        # 使用临时规则
        if use_temp_rule and temp_rule_content:
            return temp_rule_content, "临时规则"

        # 从配置获取模板
        from ...config_manager import config_manager
        system_prompts = config_manager.get_system_prompts()

        if not system_prompts:
            return default_content, "默认规则"

        prompts = system_prompts.get(prompt_type, {})
        if not prompts:
            return default_content, "默认规则"

        # 按显示名称匹配
        for key, value in prompts.items():
            if value.get('name') == template_name:
                content = value.get('content', '')
                if content:
                    return content, template_name

        # 按键名匹配
        for key, value in prompts.items():
            if key == template_name:
                content = value.get('content', '')
                if content:
                    return content, template_name

        # 未找到，使用默认
        return default_content, "默认规则"
