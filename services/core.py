"""
核心基础设施模块
提供HTTP客户端池管理
"""

import asyncio
from functools import lru_cache
from urllib.parse import urlsplit
import httpx
import os
from typing import Dict, Optional, Any, Tuple
import re


def notify_parameter_fallback(removed):
    """Only send field names, never values, prompts, credentials or the endpoint."""
    if not removed:
        return
    try:
        from server import PromptServer
        server = PromptServer.instance
        server.send_sync('prompt_assistant.warning', {
            'type': 'parameter_fallback', 'removed': sorted(removed),
        }, sid=getattr(server, 'client_id', None))
    except Exception:
        pass  # A detached GUI must not affect an otherwise successful request.


@lru_cache(maxsize=8)
def _verified_context(trust_env, ca_file, ca_dir):
    # 让 HTTPX 自己选择 CA；代理和默认 transport 共用已校验的证书上下文。
    return httpx.create_ssl_context(verify=True, trust_env=trust_env)


class HTTPClientPool:
    """
    HTTP客户端池
    管理持久化的 httpx.AsyncClient，支持连接复用
    """
    @staticmethod
    def _clients():
        # 客户端属于创建它的 loop。不要让面板请求清掉节点池，也不要持有已退出的 loop。
        loop = asyncio.get_running_loop()
        if not hasattr(loop, '_pa_http_clients'):
            loop._pa_http_clients = {}
        return loop._pa_http_clients
    
    @classmethod
    def get_client(
        cls,
        provider: str,
        base_url: Optional[str] = None,
        timeout: float = 60.0,
        proxy: Optional[str] = None,
        verify_ssl: bool = True,
        **kwargs
    ) -> httpx.AsyncClient:
        """
        获取或创建HTTP客户端（支持连接复用）
        
        参数:
            provider: 服务商标识（用于日志）
            base_url: API基础URL，作为缓存的Key
            timeout: 超时时间（秒）
            proxy: 代理设置
            verify_ssl: 是否验证SSL证书
        """
        clients = cls._clients()
        host = urlsplit(str(base_url or '')).hostname
        trust_env = kwargs.get('trust_env', host not in ('localhost', '127.0.0.1', '0.0.0.0', '::1'))
        ca = (os.getenv('SSL_CERT_FILE'), os.getenv('SSL_CERT_DIR')) if trust_env else (None, None)
        cache_key = (
            provider, base_url, ca,
            float(timeout),
            proxy or "",
            bool(verify_ssl),
            trust_env,
            tuple(sorted((key, repr(value)) for key, value in kwargs.items())),
        )
        
        if cache_key in clients:
            client = clients[cache_key]
            if not client.is_closed:
                return client
            
        # 创建新客户端
        client_kwargs = {
            'timeout': httpx.Timeout(timeout, connect=10.0, read=timeout, write=60.0),
            'verify': _verified_context(trust_env, *ca) if verify_ssl is True else verify_ssl,
            'follow_redirects': True,
            'http2': False,
            # 关键修复：根据目标地址智能控制系统代理配置
            # 避免 HTTP_PROXY/HTTPS_PROXY 拦截本地请求，同时允许外部请求（如xflow, openai）使用代理
            'trust_env': trust_env,
            # 设置连接池保持连接
            'limits': httpx.Limits(max_keepalive_connections=10, max_connections=20, keepalive_expiry=60.0)
        }        
        if proxy:
            client_kwargs['proxy'] = proxy
        
        client_kwargs.update(kwargs)
        
        client = httpx.AsyncClient(**client_kwargs)
        clients[cache_key] = client
        
        return client

    
    @classmethod
    async def close_all(cls):
        """仅在所属事件循环上释放客户端。"""
        clients = cls._clients()
        for key in list(clients):
            client = clients.pop(key)
            try:
                await client.aclose()
            except:
                pass


# Logger 类已移除，请直接从 ..utils.common 导入 log_prepare, log_complete, log_error 等函数使用。



class BaseAPIService:
    """
    API服务抽象基类
    所有服务（LLM, VLM, Baidu）的基础
    """
    
    def __init__(self, http_client_pool: HTTPClientPool = None):
        """
        初始化基类
        
        参数:
            http_client_pool: HTTP客户端池（可选，默认使用全局池）
        """
        self.http_client_pool = http_client_pool or HTTPClientPool
    
    def get_config(self) -> Dict[str, Any]:
        """
        获取服务配置（子类必须实现）
        
        返回:
            Dict: 配置字典
        """
        raise NotImplementedError("子类必须实现 get_config 方法")
    
    async def handle_error(self, error: Exception, provider: str) -> Dict[str, Any]:
        """
        统一错误处理
        
        参数:
            error: 异常对象
            provider: 服务商标识
        
        返回:
            Dict: 错误响应
        """
        from ..utils.common import format_api_error
        error_message = format_api_error(error, provider)
        return {
            "success": False,
            "error": error_message
        }
