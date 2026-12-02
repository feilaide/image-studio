"""统一重试工具：只救瞬时故障，不掩盖真错误。

用法：from modules.retry import post_with_retry, RetryExhausted

重试：超时 / 连接错误 / 状态码 500、502、503、504
不重试：401/403/404/429 及其它 4xx（鉴权、权限、地址、额度问题重试无意义且可能浪费额度）
不依赖任何业务模块，避免循环导入。
"""
from __future__ import annotations

import logging
import time

import requests

RETRYABLE_STATUS = {500, 502, 503, 504}
DEFAULT_BACKOFF = (1.0, 3.0)  # 两次重试的间隔（秒）

log = logging.getLogger(__name__)


class RetryExhausted(Exception):
    """重试次数用尽，携带最后一次的原始异常。"""

    def __init__(self, attempts: int, last_error: Exception):
        self.attempts = attempts
        self.last_error = last_error
        super().__init__(f"已重试 {attempts} 次仍失败：{last_error}")


def post_with_retry(url, *, json=None, headers=None, timeout=120,
                    attempts=3, backoff=DEFAULT_BACKOFF, session=None,
                    retry_on_timeout=True):
    """POST 请求，对瞬时故障做有限重试。

    attempts 表示总尝试次数（默认 3，即最多重试 2 次）。
    retry_on_timeout=False 时超时不重试（生图按张计费，超时可能已出图）。
    超时或连接错误：还有次数则退避后重试，次数用尽抛 RetryExhausted。
    状态码在 RETRYABLE_STATUS：还有次数则退避后重试，用尽直接返回该 Response
    （由上层翻译中文文案，本模块不做业务翻译）。
    其它 RequestException（URL 非法、schema 缺失等）：不重试，立即包装抛出。
    其它状态码（含 4xx 与 200）立刻返回，不重试。
    """
    poster = session.post if session is not None else requests.post
    last_error: Exception | None = None

    for i in range(attempts):
        last = i == attempts - 1
        try:
            resp = poster(url, json=json, headers=headers, timeout=timeout)
        except requests.Timeout as e:
            last_error = e
            if not retry_on_timeout:
                raise RetryExhausted(i + 1, e) from e
            if last:
                raise RetryExhausted(attempts, e) from e
            log.warning("请求重试 %d/%d：%s", i + 1, attempts - 1, type(e).__name__)
            time.sleep(backoff[min(i, len(backoff) - 1)])
            continue
        except requests.ConnectionError as e:
            last_error = e
            if last:
                raise RetryExhausted(attempts, e) from e
            log.warning("请求重试 %d/%d：%s", i + 1, attempts - 1, type(e).__name__)
            time.sleep(backoff[min(i, len(backoff) - 1)])
            continue
        except requests.RequestException as e:
            # 非瞬时错误（URL 非法、schema 缺失等）：不重试，立即包装交给上层
            raise RetryExhausted(i + 1, e) from e

        if resp.status_code in RETRYABLE_STATUS:
            if last:
                return resp  # 交给上层翻译
            log.warning(
                "请求重试 %d/%d：HTTP %d", i + 1, attempts - 1, resp.status_code
            )
            time.sleep(backoff[min(i, len(backoff) - 1)])
            continue

        return resp

    # 理论上不可达（循环内已处理），保留兜底
    raise RetryExhausted(attempts, last_error or RuntimeError("请求未执行"))
