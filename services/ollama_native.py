import asyncio
import json
import time
from typing import Any, Callable, Dict, Optional

import httpx

from .core import HTTPClientPool, notify_parameter_fallback
from .network_errors import network_error, safe_detail
from .ollama_utils import (
    build_ollama_final_answer_retry_payload,
    collect_ollama_message_parts,
    describe_ollama_empty_content,
    finalize_ollama_content,
    is_ollama_reasoning_only_response,
    should_retry_without_ollama_think,
)


class OllamaNativeAdapter:
    @staticmethod
    async def stream_chat(
        *,
        model: str,
        native_base: str,
        payload: Dict[str, Any],
        timeout: float,
        pbar: Any,
        stream_callback: Optional[Callable[[str], None]] = None,
        cancel_event: Optional[Any] = None,
        provider_label: str = "Ollama",
        include_reasoning: bool = False,
        caption_policy=None,
    ) -> Dict[str, Any]:
        start_time = time.perf_counter()

        try:
            client = HTTPClientPool.get_client(
                provider="ollama_native",
                base_url=native_base,
                timeout=timeout,
                verify_ssl=True,
                limits=httpx.Limits(max_keepalive_connections=5, max_connections=10),
            )
            if caption_policy:
                caption_policy.request_start = time.perf_counter()
                caption_policy.client_time = caption_policy.request_start - start_time

            async def request_once(current_payload: Dict[str, Any]) -> Dict[str, Any]:
                if cancel_event is not None and cancel_event.is_set():
                    raise asyncio.CancelledError()
                if caption_policy:
                    caption_policy.attempts += 1
                full_content = ""
                reasoning_content = ""

                async with client.stream(
                    "POST",
                    f"{native_base}/api/chat",
                    json=current_payload,
                    follow_redirects=True,
                ) as resp:
                    if resp.status_code != 200:
                        error_text = await resp.aread()
                        try:
                            error_data = json.loads(error_text)
                            error_msg = error_data.get("error", f"HTTP {resp.status_code}")
                        except Exception:
                            error_msg = f"HTTP {resp.status_code}"
                        return {
                            "success": False,
                            "error": error_msg,
                            "status_code": resp.status_code,
                        }

                    async for line in resp.aiter_lines():
                        if not line:
                            continue
                        try:
                            chunk_data = json.loads(line)

                            if chunk_data.get("error"):
                                error_msg = chunk_data.get("error")
                                if isinstance(error_msg, dict):
                                    error_msg = error_msg.get("message", str(error_msg))
                                else:
                                    error_msg = str(error_msg)
                                lowered = error_msg.lower()
                                status_code = 400 if (
                                    "think" in lowered
                                    or "support" in lowered
                                    or "invalid" in lowered
                                ) else 200
                                return {
                                    "success": False,
                                    "error": error_msg,
                                    "status_code": status_code,
                                    "partial": bool(full_content or reasoning_content),
                                }

                            message = chunk_data.get("message")
                            if message and isinstance(message, dict):
                                content, reasoning = collect_ollama_message_parts(message)
                                if reasoning:
                                    reasoning_content += reasoning
                                    progress_count = len(full_content) + len(reasoning_content)
                                    pbar.set_generating(progress_count)
                                    pbar.update(progress_count)
                                if content:
                                    if caption_policy and not caption_policy.first_text:
                                        caption_policy.first_text = time.perf_counter()
                                    full_content += content
                                    progress_count = len(full_content) + len(reasoning_content)
                                    pbar.set_generating(progress_count)
                                    pbar.update(progress_count)
                                    if stream_callback:
                                        stream_callback(content)

                            if chunk_data.get("done", False):
                                if chunk_data.get('done_reason') == 'length':
                                    return {'success': False, 'error': 'Ollama 输出被截断，请检查输出上限与上下文长度。'}
                                success, final_content = finalize_ollama_content(
                                    full_content,
                                    reasoning_content,
                                    include_reasoning=include_reasoning,
                                )
                                if success:
                                    pbar.done(
                                        char_count=len(final_content),
                                        elapsed_ms=int((time.perf_counter() - start_time) * 1000),
                                    )
                                    return {"success": True, "content": final_content}

                                return {
                                    "success": False,
                                    "error": describe_ollama_empty_content(full_content, reasoning_content),
                                    "status_code": 200,
                                    "reasoning": reasoning_content,
                                }
                        except asyncio.CancelledError:
                            raise
                        except Exception:
                            if caption_policy:
                                return {'success': False, 'error': 'Ollama 流式响应格式异常，未输出不完整的结果。'}
                            continue

                if caption_policy:
                    return {'success': False, 'error': 'Ollama 响应未完整结束，未输出不完整的结果。'}
                success, final_content = finalize_ollama_content(
                    full_content,
                    reasoning_content,
                    include_reasoning=include_reasoning,
                )
                if success:
                    return {"success": True, "content": final_content}
                return {
                    "success": False,
                    "error": describe_ollama_empty_content(full_content, reasoning_content),
                    "status_code": 200,
                    "reasoning": reasoning_content,
                }

            async def monitor_interrupts(target_task: asyncio.Task) -> bool:
                while not target_task.done():
                    is_interrupted = False
                    if cancel_event is not None and cancel_event.is_set():
                        is_interrupted = True
                    else:
                        try:
                            from server import PromptServer
                            if (
                                hasattr(PromptServer.instance, "execution_interrupted")
                                and PromptServer.instance.execution_interrupted
                            ):
                                is_interrupted = True
                        except Exception:
                            pass

                    if is_interrupted:
                        target_task.cancel()
                        return True
                    await asyncio.sleep(0.1)
                return False

            request_payload = payload.copy()
            req_task = asyncio.create_task(request_once(request_payload))
            monitor_task = asyncio.create_task(monitor_interrupts(req_task))

            try:
                result = await req_task

                if should_retry_without_ollama_think(request_payload, result):
                    request_payload = request_payload.copy()
                    request_payload.pop("think", None)
                    if not monitor_task.done():
                        monitor_task.cancel()
                    await asyncio.gather(monitor_task, return_exceptions=True)
                    req_task = asyncio.create_task(request_once(request_payload))
                    monitor_task = asyncio.create_task(monitor_interrupts(req_task))
                    result = await req_task

                if not caption_policy and not result.get('partial') and is_ollama_reasoning_only_response(result):
                    retry_payload = build_ollama_final_answer_retry_payload(request_payload)
                    if 'think' not in request_payload:
                        retry_payload.pop('think', None)
                    request_payload = retry_payload
                    if not monitor_task.done():
                        monitor_task.cancel()
                    await asyncio.gather(monitor_task, return_exceptions=True)
                    req_task = asyncio.create_task(request_once(retry_payload))
                    monitor_task = asyncio.create_task(monitor_interrupts(req_task))
                    result = await req_task

                if result.get('success') and 'think' in payload and 'think' not in request_payload:
                    notify_parameter_fallback({'think'})
                # 先按原始信息判断 think 降级，再脱敏展示，避免改变重试条件。
                if not result.get("success"):
                    result["error"] = safe_detail(result.get("error"), fallback="Ollama 未返回错误详情")
                    if not getattr(pbar, "_closed", False):
                        pbar.error(result["error"])
                return result
            except asyncio.CancelledError:
                pbar.cancel(f"任务被中断 | 服务:{provider_label}")
                return {"success": False, "error": "任务被中断", "interrupted": True}
            finally:
                if not monitor_task.done():
                    monitor_task.cancel()
                await asyncio.gather(monitor_task, return_exceptions=True)
        except Exception as req_err:
            detail = f"{provider_label}：{network_error(req_err, ollama=True)}"
            if pbar:
                pbar.error(detail)
            return {"success": False, "error": detail}
