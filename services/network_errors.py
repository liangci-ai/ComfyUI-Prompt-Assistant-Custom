"""HTTP 错误提示：异常可能带有完整请求地址、请求头或响应体，不直接回显。"""

import asyncio
import errno
import json
import re
import ssl

import httpx


def network_error(exc: Exception, *, ollama=False) -> str:
    """只用异常类型和固定提示；连接被拒时也识别 HTTPX 包装的系统异常。"""
    check = '请确认 Ollama 已启动，并检查服务地址和端口' if ollama else '请检查服务地址、端口、网络和代理设置'
    if isinstance(exc, httpx.ConnectTimeout):
        return f'连接超时，{check}。'
    if isinstance(exc, httpx.ReadTimeout):
        return '读取响应超时，模型加载或生成可能较慢，请检查服务状态和网络后重试。'
    if isinstance(exc, httpx.WriteTimeout):
        return '发送请求超时，请检查网络和上传内容大小。'
    if isinstance(exc, httpx.PoolTimeout):
        return '等待可用连接超时，请减少并发请求或稍后重试。'
    if isinstance(exc, (httpx.TimeoutException, asyncio.TimeoutError, TimeoutError)):
        return f'网络请求超时，{check}。'
    if isinstance(exc, (httpx.ConnectError, ConnectionRefusedError, ssl.SSLError, OSError)):
        cause = exc
        # HTTPX → httpcore → socket；不要把异常原文或地址带入返回值。
        for _ in range(6):
            if cause is None:
                break
            if (isinstance(cause, ConnectionRefusedError) or getattr(cause, 'errno', None) in (errno.ECONNREFUSED, 10061)
                    or re.search(r'connection refused|actively refused|10061|拒绝连接|积极拒绝', str(cause), re.I)):
                return f'服务拒绝连接，{check}。'
            if isinstance(cause, ssl.SSLError) or 'CERTIFICATE_VERIFY_FAILED' in str(cause):
                return 'TLS 连接失败，请检查服务证书、系统时间及代理设置。'
            cause = cause.__cause__ or cause.__context__
    if isinstance(exc, httpx.ConnectError):
        return f'无法连接到服务，{check}。'
    if isinstance(exc, httpx.ProxyError):
        return '代理连接失败，请检查代理地址、认证和网络设置。'
    if isinstance(exc, (httpx.RemoteProtocolError, httpx.NetworkError, httpx.StreamError, ConnectionError, EOFError)):
        return '网络连接中断，未收到完整响应，请检查网络、代理或服务运行状态。'
    if isinstance(exc, (httpx.InvalidURL, httpx.UnsupportedProtocol)):
        return '服务地址无效，请检查 Base URL 和 http/https 协议。'
    if isinstance(exc, (UnicodeEncodeError, httpx.LocalProtocolError)):
        return '网络请求编码异常，请检查 API Key 或 URL 是否含非法字符、引号或空格。'
    if isinstance(exc, (json.JSONDecodeError, UnicodeDecodeError, httpx.DecodingError)):
        return '服务返回空内容或无效数据，请检查接口地址和协议。'
    if isinstance(exc, httpx.HTTPStatusError):
        return f'服务返回 HTTP {exc.response.status_code}，请检查服务配置及权限。'
    return f'网络请求异常（{type(exc).__name__}），{check}。'


def safe_detail(message, api_key='', *, fallback='服务未返回错误详情') -> str:
    """脱敏服务端错误详情，先处理完整文本再截断，防止截出部分密钥。"""
    text = str(message or '').strip()
    if api_key:
        text = text.replace(api_key, '***')
    text = re.sub(r'''(?i)https?://[^\s'"<>]+''', '[地址已隐藏]', text)
    text = re.sub(r'''(?i)\b(bearer\s+|(?:api[_-]?key|key|token|secret|signature)["']?\s*[:=]\s*["']?)[^\s'",;&]+''', r'\1***', text)
    return text[:500] or fallback
