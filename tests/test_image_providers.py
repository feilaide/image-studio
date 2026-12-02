"""多模型适配层测试：零真实 API，unittest + mock。"""
from __future__ import annotations

import base64
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))

import PIL.Image as Image


def _mkimg(w=64, h=64, color="blue"):
    cmap = {"r": "red", "g": "green", "b": "blue", "w": "white",
            "c": "cyan", "cy": "cyan", "o": "orange", "m": "magenta"}
    if color in cmap:
        color = cmap[color]
    return Image.new("RGB", (w, h), color)


def _ok_resp_json(data, **kw):
    class _R:
        status_code = 200
        def json(self): return data
        @property
        def text(self): return json.dumps(data)
        def __enter__(self): return self
        def __exit__(self, *a): pass
    return _R()


def _err_resp_json(status, body=""):
    class _R:
        def __init__(self):
            self.status_code = status
            self._body = body
        def json(self):
            class _E:
                def __init__(self, b): self._b = b
                def get(self, k, default=None): return default
            return {"error": {"message": self._body}}
        @property
        def text(self): return self._body
    return _R()


# ============================================================
# TestSeedream
# ============================================================

class TestSeedream(unittest.TestCase):

    def setUp(self):
        self.env = {
            "ARK_API_KEY": "fake_ark_key",
            "ARK_BASE_URL": "https://ark.cn-beijing.volces.com/api/v3",
            "ARK_EP_SEEDREAM": "ep-seedream-fake",
        }

    def _pil_to_png_b64(self, img):
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode()

    def _gen(self, **kw):
        from modules.image_providers import generate_image
        resp_data = {"data": [{"b64_json": self._pil_to_png_b64(_mkimg(color="green"))}]}
        with mock.patch.dict("os.environ", self.env):
            with mock.patch("modules.image_providers.requests.post") as m_post:
                m_post.return_value = _ok_resp_json(resp_data)
                return generate_image("seedream", "prompt", **kw), m_post

    def test_payload_size_tier(self):
        result, m_post = self._gen(size="2K")
        payload = m_post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "ep-seedream-fake")
        self.assertEqual(payload["size"], "2K")
        self.assertIn("response_format", payload)
        self.assertTrue(payload["watermark"] is False)
        # 返回 PIL.Image
        self.assertIsInstance(result, Image.Image)

    def test_payload_pixel_size(self):
        """seedream 也能直接接受宽x高。"""
        result, m_post = self._gen(size="3136x1344")
        payload = m_post.call_args.kwargs["json"]
        self.assertEqual(payload["size"], "3136x1344")

    def test_payload_with_refs(self):
        refs = [_mkimg(color="red"), _mkimg(color="blue")]
        result, m_post = self._gen(refs=refs, size="1k")
        payload = m_post.call_args.kwargs["json"]
        self.assertEqual(len(payload["image"]), 2)
        self.assertTrue(all(x.startswith("data:image/jpeg;base64,") for x in payload["image"]))
        # 小写归一
        self.assertEqual(payload["size"], "1K")

    def test_headers_bearer(self):
        result, m_post = self._gen()
        headers = m_post.call_args.kwargs["headers"]
        self.assertIn("Bearer fake_ark_key", headers["Authorization"])

    def test_endpoint(self):
        result, m_post = self._gen()
        url = m_post.call_args.args[0]
        self.assertIn("/images/generations", url)

    def test_response_url_path(self):
        """返回 data[0].url 时走下载。"""
        from modules.image_providers import generate_image
        img_bytes = _mkimg().tobytes()
        with mock.patch.dict("os.environ", self.env):
            with mock.patch("modules.image_providers.requests.post") as m_post:
                m_post.return_value = _ok_resp_json({"data": [{"url": "https://fake/img.png"}]})
                with mock.patch("modules.image_providers.requests.get") as m_get:
                    m_get.return_value = mock.MagicMock(
                        status_code=200, content=Image.new("RGB", (64, 64)).tobytes()
                    )
                    # 但 Image.open 需要真实图片头，这里直接 patch Image.open
                    with mock.patch("PIL.Image.open", return_value=Image.new("RGB", (64, 64))):
                        result = generate_image("seedream", "p")
        self.assertIsInstance(result, Image.Image)


# ============================================================
# TestQwen
# ============================================================

class TestQwen(unittest.TestCase):

    def setUp(self):
        self.env = {
            "DASHSCOPE_API_KEY": "sk-fake-qwen-key",
            "QWEN_BASE_URL": "https://dashscope.aliyuncs.com",
            "QWEN_IMAGE_MODEL": "qwen-image-3.0",
        }

    def _gen(self, **kw):
        from modules.image_providers import generate_image
        resp_data = {
            "output": {
                "choices": [{
                    "message": {"content": [{"image": "https://fake-qwen/img.png"}]}
                }]
            },
        }
        with mock.patch.dict("os.environ", self.env):
            with mock.patch("modules.image_providers.requests.post") as m_post:
                m_post.return_value = _ok_resp_json(resp_data)
                with mock.patch("modules.image_providers.requests.get") as m_get:
                    m_get.return_value = mock.MagicMock(
                        status_code=200,
                        content=Image.new("RGB", (64, 64)).tobytes(),
                    )
                    with mock.patch("PIL.Image.open", return_value=Image.new("RGB", (64, 64))):
                        return generate_image("qwen", "prompt", **kw), m_post

    def test_messages_format(self):
        result, m_post = self._gen()
        payload = m_post.call_args.kwargs["json"]
        # 原生端点不是 OpenAI compatible-mode
        self.assertIn("input", payload)
        self.assertIn("messages", payload["input"])
        msg = payload["input"]["messages"][0]
        self.assertEqual(msg["role"], "user")
        content = msg["content"]
        self.assertTrue(isinstance(content, list))
        # 第一项是 {"text": prompt}
        self.assertEqual(content[0]["text"], "prompt")

    def test_size_in_parameters_with_star(self):
        """size 在 parameters.size，且分隔符是 *。"""
        result, m_post = self._gen(size="2K")
        payload = m_post.call_args.kwargs["json"]
        self.assertIn("parameters", payload)
        self.assertEqual(payload["parameters"]["size"], "2048*2048")  # 档位转像素 + *
        self.assertEqual(payload["parameters"]["n"], 1)
        self.assertIn("negative_prompt", payload["parameters"])

    def test_refs_in_content(self):
        refs = [_mkimg(color="red")]
        result, m_post = self._gen(refs=refs)
        payload = m_post.call_args.kwargs["json"]
        content = payload["input"]["messages"][0]["content"]
        # text + image 两项
        self.assertEqual(len(content), 2)
        self.assertEqual(content[1]["image"].split(":")[0], "data")  # data URL

    def test_endpoint_native(self):
        result, m_post = self._gen()
        url = m_post.call_args.args[0]
        self.assertIn("multimodal-generation", url)
        # 不是 compatible-mode（提示词说旧路径 404）
        self.assertNotIn("compatible-mode", url)


# ============================================================
# TestZImage
# ============================================================

class TestZImage(unittest.TestCase):

    def setUp(self):
        self.env = {
            "SILICONFLOW_API_KEY": "sk-fake-zimage",
            "ZIMAGE_BASE_URL": "https://api.siliconflow.cn/v1",
            "ZIMAGE_MODEL": "Tongyi-MAI/Z-Image",
        }

    def _gen(self, **kw):
        from modules.image_providers import generate_image
        resp_data = {"data": [{"url": "https://fake-z/image.png"}]}
        with mock.patch.dict("os.environ", self.env):
            with mock.patch("modules.image_providers.requests.post") as m_post:
                m_post.return_value = _ok_resp_json(resp_data)
                with mock.patch("modules.image_providers.requests.get") as m_get:
                    m_get.return_value = mock.MagicMock(
                        status_code=200,
                        content=Image.new("RGB", (64, 64)).tobytes(),
                    )
                    with mock.patch("PIL.Image.open", return_value=Image.new("RGB", (64, 64))):
                        return generate_image("zimage", "prompt", **kw), m_post

    def test_image_size_field(self):
        result, m_post = self._gen(size="2K")
        payload = m_post.call_args.kwargs["json"]
        self.assertIn("image_size", payload)
        self.assertEqual(payload["image_size"], "2048x2048")  # 档位转像素
        self.assertIn("negative_prompt", payload)
        self.assertNotIn("size", payload)

    def test_refs_raise(self):
        """zimage 传 refs 必须抛错，不能静默丢。"""
        from modules.image_providers import generate_image, ImageProviderError
        refs = [_mkimg()]
        with mock.patch.dict("os.environ", self.env):
            with self.assertRaises(ImageProviderError) as ctx:
                generate_image("zimage", "prompt", refs=refs)
        self.assertIn("多参考请用 seedream/qwen", str(ctx.exception))


# ============================================================
# TestSizeNormalize
# ============================================================

class TestSizeNormalize(unittest.TestCase):

    def _norm(self, provider, size):
        from modules.image_providers import _normalize_size, PROVIDERS
        return _normalize_size(size, PROVIDERS[provider])

    def test_seedream_tier_passthrough(self):
        self.assertEqual(self._norm("seedream", "2K"), "2K")
        self.assertEqual(self._norm("seedream", "1k"), "1K")

    def test_seedream_pixel_passthrough(self):
        self.assertEqual(self._norm("seedream", "3136x1344"), "3136x1344")

    def test_qwen_tier_to_pixel_star(self):
        self.assertEqual(self._norm("qwen", "2K"), "2048*2048")
        # v29：长边超 2048 按比例钳制
        self.assertEqual(self._norm("qwen", "4k"), "2048*2048")

    def test_zimage_tier_to_pixel(self):
        self.assertEqual(self._norm("zimage", "2K"), "2048x2048")

    def test_illegal_ratio(self):
        from modules.image_providers import _normalize_size, PROVIDERS, ImageProviderError
        with self.assertRaises(ImageProviderError):
            _normalize_size("2x99999", PROVIDERS["seedream"])

    def test_illegal_pixels_too_small(self):
        from modules.image_providers import _normalize_size, PROVIDERS, ImageProviderError
        with self.assertRaises(ImageProviderError):
            _normalize_size("10x10", PROVIDERS["seedream"])

    def test_illegal_format(self):
        from modules.image_providers import _normalize_size, PROVIDERS, ImageProviderError
        with self.assertRaises(ImageProviderError):
            _normalize_size("abc", PROVIDERS["seedream"])

    def test_empty_raises(self):
        from modules.image_providers import _normalize_size, PROVIDERS, ImageProviderError
        with self.assertRaises(ImageProviderError):
            _normalize_size("", PROVIDERS["seedream"])


# ============================================================
# TestErrorCodes
# ============================================================

class TestErrorCodes(unittest.TestCase):

    def test_401_translate(self):
        from modules.image_providers import _translate_http_error
        self.assertIn("API Key 无效", _translate_http_error(401, ""))

    def test_429_translate(self):
        from modules.image_providers import _translate_http_error
        self.assertIn("限流", _translate_http_error(429, ""))

    def test_blocked_translate(self):
        from modules.image_providers import _translate_http_error
        self.assertIn("审核拦截", _translate_http_error(400, "内容审核未通过"))

    def test_timeout(self):
        from modules.image_providers import generate_image, ImageProviderError
        env = {"ARK_API_KEY": "k", "ARK_BASE_URL": "http://fake", "ARK_EP_SEEDREAM": "ep"}
        with mock.patch.dict("os.environ", env):
            with mock.patch("modules.image_providers.requests.post") as m_post, \
                 mock.patch("time.sleep"):
                m_post.side_effect = __import__("requests").Timeout()
                with self.assertRaises(ImageProviderError) as ctx:
                    generate_image("seedream", "p")
        # v40b：生图超时不重试（可能已出图），只发 1 次
        self.assertIn("超时", str(ctx.exception))
        self.assertIn("可能已生成", str(ctx.exception))
        self.assertEqual(m_post.call_count, 1)


# ============================================================
# TestRegistry
# ============================================================

class TestRegistry(unittest.TestCase):

    def test_all_three_registered(self):
        from modules.image_providers import PROVIDERS
        self.assertIn("seedream", PROVIDERS)
        self.assertIn("qwen", PROVIDERS)
        self.assertIn("zimage", PROVIDERS)

    def test_env_names_correct(self):
        from modules.image_providers import PROVIDERS
        self.assertEqual(PROVIDERS["seedream"].key_env, "ARK_API_KEY")
        self.assertEqual(PROVIDERS["qwen"].key_env, "DASHSCOPE_API_KEY")
        self.assertEqual(PROVIDERS["zimage"].key_env, "SILICONFLOW_API_KEY")

    def test_unknown_provider_raises(self):
        from modules.image_providers import generate_image, ImageProviderError
        with self.assertRaises(ImageProviderError) as ctx:
            generate_image("unknown", "p")
        self.assertIn("未知 provider", str(ctx.exception))

    def test_prompt_empty_raises(self):
        from modules.image_providers import generate_image, ImageProviderError
        with self.assertRaises(ImageProviderError) as ctx:
            generate_image("seedream", "")
        self.assertIn("prompt 为空", str(ctx.exception))

    def test_missing_env_raises(self):
        from modules.image_providers import generate_image, ImageProviderError
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(ImageProviderError) as ctx:
                generate_image("seedream", "p")
        self.assertIn("未配置", str(ctx.exception))


# ============================================================
# TestBackwardCompat（不影响 meme_single）
# ============================================================

class TestBackwardCompat(unittest.TestCase):

    def test_meme_single_generate_single_still_works(self):
        """image_providers 是新模块，旧 meme_single.generate_single 必须完全不受影响。"""
        from modules.meme_single import generate_single, build_meme_prompt
        import inspect
        sig = inspect.signature(generate_single)
        # 签名：role_img, prompt, extra_refs=None, size="2K"（v23-修复改的）
        self.assertIn("role_img", sig.parameters)
        self.assertIn("prompt", sig.parameters)
        self.assertIn("size", sig.parameters)
        self.assertEqual(sig.parameters["size"].default, "2K")

    def test_image_providers_importable(self):
        from modules import image_providers
        self.assertTrue(hasattr(image_providers, "generate_image"))
        self.assertTrue(hasattr(image_providers, "ImageProviderError"))
        self.assertTrue(hasattr(image_providers, "PROVIDERS"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
