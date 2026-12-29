"""
VLM 节点基类
为 VLM 类节点（图像反推、视频反推等）提供专用基础能力

V3 迁移说明：
    所有原实例方法（self）均已转换为类方法（cls），以适配 V3 execute 必须为 @classmethod 的要求。
"""

import asyncio
import atexit
import concurrent.futures
import threading
from typing import Any, Callable, Dict, Optional

import torch
from comfy.model_management import InterruptProcessingException

from .base_node import BaseNode
from ...utils.image import tensor_to_base64, compute_image_hash
from ...utils.common import format_api_error
from ...services.core import HTTPClientPool


class _VisionWorker:
    """One lazy network loop, independent of Comfy's UI loop and of V3 node class clones."""
    def __init__(self):
        self.lock = threading.Lock()
        self.thread = self.loop = None

    def submit(self, func, args, kwargs):
        with self.lock:
            if not self.thread or not self.thread.is_alive():
                self.loop = asyncio.new_event_loop()
                self.thread = threading.Thread(target=self._serve, args=(self.loop,),
                                               name='PromptAssistant-VLM', daemon=True)
                self.thread.start()
            return asyncio.run_coroutine_threadsafe(func(*args, **kwargs), self.loop)

    @staticmethod
    def _serve(loop):
        asyncio.set_event_loop(loop)
        try:
            loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.run_until_complete(HTTPClientPool.close_all())
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()

    def close(self):
        with self.lock:
            if self.thread and self.thread.is_alive() and not self.loop.is_closed():
                self.loop.call_soon_threadsafe(self.loop.stop)
                self.thread.join(timeout=2)


_worker = _VisionWorker()
atexit.register(_worker.close)


class VLMNodeBase(BaseNode):
    """
    VLM 节点基类（V3 Mixin 版本）

    提供 VLM 节点专用功能：
    - VLM Provider 配置获取
    - 图像处理工具方法
    - 图像哈希计算
    - 统一的异步任务执行与中断处理
    - 动态服务/模型列表生成
    """

    @staticmethod
    def get_vlm_service_options():
        """
        获取所有可用的 VLM 服务/模型选项列表

        返回格式: ["智谱/glm-4v-flash", "Ollama/llava:Q6_K", ...]
        所有服务显示为"服务名/模型名"格式

        返回：
            List[str]: 服务/模型选项列表
        """
        from ...config_manager import config_manager

        options = []
        services = config_manager.get_all_services()

        for service in services:
            service_name = service.get('name', '')
            service_type = service.get('type', '')

            # 百度翻译没有 vlm_models，跳过
            if service_type == 'baidu':
                continue

            # 遍历 vlm_models
            vlm_models = service.get('vlm_models', [])
            for model in vlm_models:
                model_name = model.get('name', '')
                if model_name:
                    # 格式: "服务名/模型名"
                    options.append(f"{service_name}/{model_name}")

        # 如果没有任何选项，返回默认值避免 ComfyUI 报错
        if not options:
            options = ["智谱"]

        return options

    @staticmethod
    def parse_service_model(service_model_str: str):
        """
        解析"服务名/模型名"格式的字符串

        参数：
            service_model_str: 服务/模型字符串，例如 "智谱/glm-4v-flash"

        返回：
            Tuple[str, Optional[str]]: (service_id, model_name)
            - service_id: 服务 ID（如 'zhipu', 'ollama'）
            - model_name: 模型名称，如果没有则为 None
        """
        return BaseNode._match_service_model(service_model_str, 'vlm')

    @classmethod
    def _get_provider_config(
        cls,
        config_manager: Any,
        provider: str
    ) -> Optional[Dict[str, Any]]:
        """
        获取指定 VLM Provider 的配置

        参数：
            config_manager: 配置管理器实例
            provider: Provider 标识符（如 'zhipu', 'ollama' 等）

        返回：
            Provider 配置字典，如果未找到则返回 None
        """
        vision_config = config_manager.get_vision_config()

        if 'providers' in vision_config and provider in vision_config['providers']:
            return vision_config['providers'][provider]

        return None

    @classmethod
    def _image_to_base64(cls, image_tensor: torch.Tensor, quality: int = 95) -> str:
        """
        将图像 tensor 转换为 base64 编码

        参数：
            image_tensor: 图像 tensor
            quality: JPEG 压缩质量（1-100）

        返回：
            base64 编码的 data URL
        """
        return tensor_to_base64(image_tensor, quality)

    @classmethod
    def _compute_image_hash(cls, image_tensor: Optional[torch.Tensor]) -> str:
        """
        计算图像 tensor 的哈希值（用于 fingerprint_inputs）

        参数：
            image_tensor: 图像 tensor 或 None

        返回：
            MD5 哈希值的十六进制字符串
        """
        return compute_image_hash(image_tensor)

    @classmethod
    def _run_async_task(
        cls,
        async_func: Callable,
        provider: str,
        *args,
        **kwargs
    ) -> Dict[str, Any]:
        """
        在独立线程中运行异步任务，并处理中断

        这个方法封装了：
        1. 异步事件循环的创建和清理
        2. 中断异常的捕获和处理
        3. 普通异常的格式化

        参数：
            async_func: 异步函数（coroutine function）
            provider: Provider 名称（用于错误格式化）
            *args, **kwargs: 传递给 async_func 的参数

        返回：
            {"success": bool, "data": dict, "error": str} 格式的结果
        """
        result_container = {}

        def thread_target():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                # 执行异步任务
                result = loop.run_until_complete(async_func(*args, **kwargs))
                result_container['result'] = result
            except (asyncio.CancelledError, KeyboardInterrupt):
                # 捕获中断异常，不格式化错误
                print(f"{cls.LOG_PREFIX} 检测到异步任务被取消")
                result_container['result'] = {"success": False, "error": "任务被中断"}
            except Exception as e:
                # 捕获其他异常，格式化错误信息
                error_message = format_api_error(e, provider)
                result_container['result'] = {"success": False, "error": error_message}
            finally:
                loop.close()

        # 使用基类的线程中断检测方法
        cls._run_thread_with_interrupt(
            thread_target,
            (),
            task_name="异步任务"
        )
        return result_container.get('result')

    @classmethod
    def _run_vision_task(
        cls,
        vision_service_func: Callable,
        provider: str,
        *args,
        **kwargs
    ) -> Dict[str, Any]:
        """
        执行视觉任务（图像/视频分析）的统一方法

        封装了：
        1. 异步任务的线程执行
        2. 中断异常的捕获和处理
        3. API 异常的格式化

        参数：
            vision_service_func: VisionService 的异步方法（如 analyze_image, analyze_images）
            provider: Provider 名称（用于错误格式化，如 "zhipu"）
            *args, **kwargs: 传递给 vision_service_func 的参数

        返回：
            {"success": bool, "data": dict, "error": str} 格式的结果

        异常：
            InterruptProcessingException: 当检测到用户中断时
        """
        import nodes
        from server import PromptServer
        nodes.before_node_execution()
        cancel_event = threading.Event()
        kwargs['cancel_event'] = cancel_event
        future = _worker.submit(vision_service_func, args, kwargs)
        try:
            while not future.done():
                nodes.before_node_execution()
                if getattr(PromptServer.instance, 'execution_interrupted', False):
                    raise InterruptProcessingException()
                concurrent.futures.wait([future], timeout=0.1)
            result = future.result()
            if result and result.get('interrupted'):
                raise InterruptProcessingException()
            return result
        except (InterruptProcessingException, concurrent.futures.CancelledError, KeyboardInterrupt):
            raise InterruptProcessingException() from None
        except Exception as exc:
            return {'success': False, 'error': format_api_error(exc, provider)}
        finally:
            if not future.done():
                cancel_event.set()
                future.cancel()  # 只取消本次调用，不关闭共享 loop 或其他请求
