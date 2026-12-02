"""v40 重试与降级：post_with_retry 行为 + 两处接入点。零联网。

运行：python tests/test_retry_v40.py
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import requests
from PIL import Image

from modules import retry
from modules.retry import DEFAULT_BACKOFF, RETRYABLE_STATUS, RetryExhausted, post_with_retry


def _resp(status=200, body=None):
    r = Mock()
    r.status_code = status
    r.text = "" if body is None else body
    r.json.return_value = body if isinstance(body, dict) else {}
    return r


class TestPostWithRetry(unittest.TestCase):
    def test_timeout_then_success(self):
        calls = [_for_timeout(), _resp(200)]
        with patch("requests.post", side_effect=calls) as p, \
             patch("time.sleep"):
            resp = post_with_retry("http://x", backoff=(0, 0))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(p.call_count, 2)

    def test_timeout_three_times_raises(self):
        with patch("requests.post", side_effect=requests.Timeout("t")) as p, \
             patch("time.sleep"):
            with self.assertRaises(RetryExhausted) as ctx:
                post_with_retry("http://x", backoff=(0, 0))
        self.assertEqual(ctx.exception.attempts, 3)
        self.assertEqual(p.call_count, 3)

    def test_500_500_200(self):
        calls = [_resp(500), _resp(500), _resp(200)]
        with patch("requests.post", side_effect=calls) as p, \
             patch("time.sleep"):
            resp = post_with_retry("http://x", backoff=(0, 0))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(p.call_count, 3)

    def test_500_three_times_returns_last(self):
        with patch("requests.post", return_value=_resp(500)) as p, \
             patch("time.sleep"):
            resp = post_with_retry("http://x", backoff=(0, 0))
        self.assertEqual(resp.status_code, 500)  # 不抛，交给上层翻译
        self.assertEqual(p.call_count, 3)

    def test_429_no_retry(self):
        with patch("requests.post", return_value=_resp(429)) as p, \
             patch("time.sleep"):
            resp = post_with_retry("http://x", backoff=(0, 0))
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(p.call_count, 1)

    def test_401_no_retry(self):
        with patch("requests.post", return_value=_resp(401)) as p:
            resp = post_with_retry("http://x", backoff=(0, 0))
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(p.call_count, 1)

    def test_200_no_retry(self):
        with patch("requests.post", return_value=_resp(200)) as p:
            resp = post_with_retry("http://x", backoff=(0, 0))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(p.call_count, 1)

    def test_backoff_applied(self):
        calls = [_resp(500), _resp(200)]
        with patch("requests.post", side_effect=calls), \
             patch("time.sleep") as s:
            post_with_retry("http://x", backoff=(2, 5))
        s.assert_called_once_with(2)

    def test_backoff_defaults(self):
        self.assertEqual(DEFAULT_BACKOFF, (1.0, 3.0))
        self.assertEqual(RETRYABLE_STATUS, {500, 502, 503, 504})

    def test_connection_error_retry_then_success(self):
        calls = [requests.ConnectionError("c"), _resp(200)]
        with patch("requests.post", side_effect=calls) as p, \
             patch("time.sleep"):
            resp = post_with_retry("http://x", backoff=(0, 0))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(p.call_count, 2)

    def test_attempts_param_respected(self):
        with patch("requests.post", side_effect=requests.Timeout("t")) as p, \
             patch("time.sleep"):
            with self.assertRaises(RetryExhausted) as ctx:
                post_with_retry("http://x", attempts=2, backoff=(0, 0))
        self.assertEqual(ctx.exception.attempts, 2)
        self.assertEqual(p.call_count, 2)

    def test_no_key_leaked_in_message(self):
        with patch("requests.post", side_effect=requests.Timeout("t")), \
             patch("time.sleep"):
            with self.assertRaises(RetryExhausted) as ctx:
                post_with_retry("http://x", backoff=(0, 0),
                                headers={"Authorization": "Bearer sk-secret-123"})
        self.assertNotIn("sk-secret-123", str(ctx.exception))


class TestNonTransientError(unittest.TestCase):
    """v40b：非瞬时 RequestException 不重试，且 attempts 为真实尝试次数。"""

    def test_invalid_url_no_retry(self):
        err = requests.exceptions.InvalidURL("bad url")
        with patch("requests.post", side_effect=err) as p:
            with self.assertRaises(RetryExhausted) as ctx:
                post_with_retry("http://x", backoff=(0, 0))
        self.assertEqual(ctx.exception.attempts, 1)
        self.assertEqual(p.call_count, 1)
        self.assertIs(ctx.exception.last_error, err)

    def test_missing_schema_no_retry(self):
        err = requests.exceptions.MissingSchema("no schema")
        with patch("requests.post", side_effect=err) as p:
            with self.assertRaises(RetryExhausted) as ctx:
                post_with_retry("http://x", backoff=(0, 0))
        self.assertEqual(ctx.exception.attempts, 1)
        self.assertEqual(p.call_count, 1)

    def test_ssl_error_still_retries(self):
        # SSLError 是 ConnectionError 子类，应照常重试
        err = requests.exceptions.SSLError("ssl")
        with patch("requests.post", side_effect=err) as p, \
             patch("time.sleep"):
            with self.assertRaises(RetryExhausted) as ctx:
                post_with_retry("http://x", backoff=(0, 0))
        self.assertEqual(ctx.exception.attempts, 3)
        self.assertEqual(p.call_count, 3)


class TestNoTimeoutRetry(unittest.TestCase):
    """v40b：retry_on_timeout=False 时超时不重试，连接错误与 5xx 仍重试。"""

    def test_timeout_no_retry(self):
        with patch("requests.post", side_effect=requests.Timeout("t")) as p, \
             patch("time.sleep"):
            with self.assertRaises(RetryExhausted) as ctx:
                post_with_retry("http://x", backoff=(0, 0), retry_on_timeout=False)
        self.assertEqual(ctx.exception.attempts, 1)
        self.assertEqual(p.call_count, 1)

    def test_connection_error_still_retries(self):
        with patch("requests.post", side_effect=requests.ConnectionError("c")) as p, \
             patch("time.sleep"):
            with self.assertRaises(RetryExhausted) as ctx:
                post_with_retry("http://x", backoff=(0, 0), retry_on_timeout=False)
        self.assertEqual(ctx.exception.attempts, 3)
        self.assertEqual(p.call_count, 3)

    def test_5xx_still_retries(self):
        calls = [_resp(500), _resp(500), _resp(200)]
        with patch("requests.post", side_effect=calls) as p, \
             patch("time.sleep"):
            resp = post_with_retry("http://x", backoff=(0, 0), retry_on_timeout=False)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(p.call_count, 3)

    def test_retry_logs_warning(self):
        with patch("requests.post", return_value=_resp(500)), \
             patch("time.sleep"), \
             patch("modules.retry.log") as lg:
            post_with_retry("http://x", backoff=(0, 0))
        self.assertEqual(lg.warning.call_count, 2)
        # 日志参数里不得出现 headers / key
        for call in lg.warning.call_args_list:
            self.assertNotIn("Authorization", str(call))


def _for_timeout():
    return requests.Timeout("t")


class TestImageProviderIntegration(unittest.TestCase):
    def test_continuous_connection_error_raises_provider_error(self):
        from modules import image_providers as ip

        fake_spec = Mock()
        fake_spec.max_refs = 14
        with patch.dict(ip.PROVIDERS, {"seedream": fake_spec}, clear=False), \
             patch.object(ip, "_build_payload", return_value=({}, {}, "http://x")), \
             patch("requests.post", side_effect=requests.ConnectionError("c")), \
             patch("time.sleep"):
            with self.assertRaises(ip.ImageProviderError) as ctx:
                ip.generate_image("seedream", "一个人")
        self.assertIn("已尝试 3 次", str(ctx.exception))

    def test_timeout_no_retry_message(self):
        """生图超时不重试：只发 1 次，提示「可能已生成」。"""
        from modules import image_providers as ip

        fake_spec = Mock()
        fake_spec.max_refs = 14
        with patch.dict(ip.PROVIDERS, {"seedream": fake_spec}, clear=False), \
             patch.object(ip, "_build_payload", return_value=({}, {}, "http://x")), \
             patch("requests.post", side_effect=requests.Timeout("t")) as p, \
             patch("time.sleep"):
            with self.assertRaises(ip.ImageProviderError) as ctx:
                ip.generate_image("seedream", "一个人")
        msg = str(ctx.exception)
        self.assertIn("可能已生成", msg)
        self.assertIn("不要立即重复提交", msg)
        self.assertEqual(p.call_count, 1)

    def test_invalid_url_wrapped_as_provider_error(self):
        """非瞬时错误也必须变成中文 ImageProviderError，且只尝试 1 次。"""
        from modules import image_providers as ip

        fake_spec = Mock()
        fake_spec.max_refs = 14
        with patch.dict(ip.PROVIDERS, {"seedream": fake_spec}, clear=False), \
             patch.object(ip, "_build_payload", return_value=({}, {}, "http://x")), \
             patch("requests.post",
                   side_effect=requests.exceptions.InvalidURL("bad url")) as p:
            with self.assertRaises(ip.ImageProviderError) as ctx:
                ip.generate_image("seedream", "一个人")
        self.assertIn("已尝试 1 次", str(ctx.exception))
        self.assertEqual(p.call_count, 1)


class TestArkClientIntegration(unittest.TestCase):
    def test_continuous_timeout_raises_vision_error(self):
        from modules import ark_client as ac

        img = Image.new("RGB", (8, 8), "white")
        with patch.object(ac, "ARK_API_KEY", "test-key"), \
             patch.object(ac, "ARK_EP_VISION", "ep-test"), \
             patch("requests.post", side_effect=requests.Timeout("t")) as p, \
             patch("time.sleep"):
            with self.assertRaises(ac.ArkVisionError) as ctx:
                ac.analyze_image(img)
        self.assertIn("已尝试 3 次", str(ctx.exception))
        self.assertNotIn("test-key", str(ctx.exception))
        # 视觉理解保留超时重试（chat 按 token 计费，无重复出图风险）
        self.assertEqual(p.call_count, 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
