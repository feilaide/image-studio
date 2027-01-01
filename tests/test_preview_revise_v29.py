"""多模型 max_refs + 提示词改词 + 单页手动合成出预览测试。零真实网络。"""
from __future__ import annotations

import base64
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import PIL.Image as Image

from modules import blueprint, image_providers
from modules.blueprint import BlueprintError

_ANATOMY = "全图一人两足直立，禁止额外四肢、禁止角色融合、禁止多余肢体"


def _png_b64(img):
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


class _Resp:
    def __init__(self, data, status=200, content=b""):
        self.status_code = status
        self._data = data
        self.content = content

    def json(self):
        return self._data

    @property
    def text(self):
        return json.dumps(self._data)


class TestMaxRefs(unittest.TestCase):

    def test_values(self):
        self.assertEqual(image_providers.PROVIDERS["qwen"].max_refs, 3)
        self.assertEqual(image_providers.PROVIDERS["seedream"].max_refs, 14)
        self.assertEqual(image_providers.PROVIDERS["zimage"].max_refs, 0)

    def _post_with_refs(self, provider, env, n_refs, resp_data, extra_patch=None):
        refs = [Image.new("RGB", (8, 8), (i * 20 % 255, 10, 10)) for i in range(n_refs)]
        with mock.patch.dict("os.environ", env), \
             mock.patch.object(image_providers.requests, "post", return_value=_Resp(resp_data)) as m_post:
            if extra_patch:
                with extra_patch:
                    image_providers.generate_image(provider, "p", refs, size="1K")
            else:
                image_providers.generate_image(provider, "p", refs, size="1K")
        return m_post.call_args.kwargs["json"]

    def test_qwen_truncated_to_3(self):
        env = {"DASHSCOPE_API_KEY": "k", "QWEN_BASE_URL": "https://fake",
               "QWEN_IMAGE_MODEL": "qwen-image-3.0"}
        data = {"output": {"choices": [{"message": {"content": [{"image": "https://fake/i.png"}]}}]}}
        patch = mock.patch.object(image_providers.requests, "get",
                                  return_value=_Resp({}, content=b"x"))
        with mock.patch("PIL.Image.open", return_value=Image.new("RGB", (8, 8))):
            payload = self._post_with_refs("qwen", env, 5, data, patch)
        content = payload["input"]["messages"][0]["content"]
        images = [c for c in content if "image" in c]
        self.assertEqual(len(images), 3)
        self.assertEqual(content[0].get("text"), "p")   # 首位仍是文本

    def test_seedream_truncated_to_14(self):
        env = {"ARK_API_KEY": "k", "ARK_BASE_URL": "https://fake", "ARK_EP_SEEDREAM": "ep"}
        data = {"data": [{"b64_json": _png_b64(Image.new("RGB", (8, 8), "green"))}]}
        payload = self._post_with_refs("seedream", env, 20, data)
        self.assertEqual(len(payload["image"]), 14)

    def test_qwen_size_clamped_2048(self):
        spec = image_providers.PROVIDERS["qwen"]
        self.assertEqual(image_providers._normalize_size("2K", spec), "2048*2048")
        self.assertEqual(image_providers._normalize_size("4K", spec), "2048*2048")
        self.assertEqual(image_providers._normalize_size("3136x1344", spec), "2048*877")


class TestRevisePrompt(unittest.TestCase):

    def test_success_keeps_constraints(self):
        current = f"画面中央是主角，{_ANATOMY}。禁止出现：多余肢体、角色融合。"
        new = f"画面中央是主角，小橘猫移到左下角，{_ANATOMY}。禁止出现：多余肢体、角色融合。"
        with mock.patch.object(blueprint.ark_chat, "call_ark_chat", return_value=new):
            out = blueprint.revise_prompt(current, "把小橘猫移到左下角")
        self.assertEqual(out, new)

    def test_exception_falls_back(self):
        current = f"原提示词，{_ANATOMY}。"
        with mock.patch.object(blueprint.ark_chat, "call_ark_chat", side_effect=RuntimeError("boom")):
            self.assertEqual(blueprint.revise_prompt(current, "改背景"), current)

    def test_empty_return_falls_back(self):
        current = f"原提示词，{_ANATOMY}。"
        with mock.patch.object(blueprint.ark_chat, "call_ark_chat", return_value=None):
            self.assertEqual(blueprint.revise_prompt(current, "改背景"), current)

    def test_constraint_lost_falls_back(self):
        current = f"原提示词，{_ANATOMY}。禁止出现：多余肢体。"
        bad = "改完以后没有硬约束了。"
        with mock.patch.object(blueprint.ark_chat, "call_ark_chat", return_value=bad):
            self.assertEqual(blueprint.revise_prompt(current, "改背景"), current)

    def test_default_baseline_used(self):
        """must_keep=None 时，默认基线里当前提示词含有的条目必须保留。"""
        current = f"原提示词，{_ANATOMY}。"
        bad = "改完没硬约束"
        with mock.patch.object(blueprint.ark_chat, "call_ark_chat", return_value=bad):
            self.assertEqual(blueprint.revise_prompt(current, "改背景"), current)

    def test_explicit_must_keep(self):
        current = "原提示词，特殊约束XYZ。"
        new = "新提示词，特殊约束XYZ。"
        with mock.patch.object(blueprint.ark_chat, "call_ark_chat", return_value=new):
            out = blueprint.revise_prompt(current, "调整", must_keep=["特殊约束XYZ"])
        self.assertEqual(out, new)

    def test_empty_feedback_returns_current(self):
        current = f"原提示词，{_ANATOMY}。"
        with mock.patch.object(blueprint.ark_chat, "call_ark_chat") as m:
            out = blueprint.revise_prompt(current, "   ")
        self.assertEqual(out, current)
        m.assert_not_called()

    def test_code_fence_stripped(self):
        current = f"原提示词，{_ANATOMY}。"
        wrapped = f"```text\n改后的提示词，{_ANATOMY}。\n```"
        with mock.patch.object(blueprint.ark_chat, "call_ark_chat", return_value=wrapped):
            out = blueprint.revise_prompt(current, "改")
        self.assertTrue(out.startswith("改后的提示词"))
        self.assertNotIn("```", out)


class TestPreviewHandlers(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        import gradio as gr
        gr.Blocks.launch = lambda *a, **k: None
        import app as app_module
        cls.app = app_module

    def test_preview_success(self):
        fake_img = Image.new("RGB", (16, 16))
        with mock.patch("modules.image_providers.generate_image", return_value=fake_img) as m_gen, \
             mock.patch.object(self.app, "_collect_refs", return_value=[]) as m_refs, \
             mock.patch.object(self.app.gr, "Info"), mock.patch.object(self.app.gr, "Warning"):
            img, status = self.app._do_preview("格温", None, "夜晚天台", ["橘猫"], "总提示词", "qwen")
        self.assertIs(img, fake_img)
        self.assertTrue(status.startswith("✅"))
        self.assertEqual(m_gen.call_args.args[0], "qwen")
        self.assertEqual(m_gen.call_args.args[1], "总提示词")
        # 场景图 + 场景描述一起拼成 refs 用的 state（132）
        self.assertEqual(m_refs.call_args.args[1], {"img": None, "prompt": "夜晚天台"})
        self.assertEqual(m_refs.call_args.args[2], ["橘猫"])

    def test_preview_empty_prompt_no_call(self):
        with mock.patch("modules.image_providers.generate_image") as m_gen, \
             mock.patch.object(self.app.gr, "Info"), mock.patch.object(self.app.gr, "Warning"):
            img, status = self.app._do_preview("A", None, "", [], "   ", "qwen")
        m_gen.assert_not_called()
        self.assertIn("⚠️", status)

    def test_preview_failure_returns_status(self):
        with mock.patch("modules.image_providers.generate_image", side_effect=RuntimeError("boom")), \
             mock.patch.object(self.app, "_collect_refs", return_value=[]), \
             mock.patch.object(self.app.gr, "Info"), mock.patch.object(self.app.gr, "Warning"):
            img, status = self.app._do_preview("A", None, "", [], "p", "qwen")
        self.assertIn("❌", status)

    def test_old_caption_ui_gone(self):
        for n in ("meme_out", "meme_gen_btn", "cap_text", "cap_style", "cap_apply_btn",
                  "cap_save_btn", "cap_status", "cap_result", "_do_caption"):
            self.assertFalse(hasattr(self.app, n), n)

    def test_studio_single_page_ui_present(self):
        for n in ("meme_role", "scene_img", "scene_text", "elem_multiselect", "meme_style",
                  "provider_dd", "meme_extra", "total_prompt_gen_btn", "meme_prompt_full",
                  "preview_btn", "preview_image", "round_text",
                  "meme_save_btn", "meme_send_btn", "meme_save_info"):
            self.assertTrue(hasattr(self.app, n), n)

    def test_revise_finalize_ui_gone(self):
        # 132：④ 成品页（改画面 / 改字幕 / 定稿 / 退回）整页删除
        for n in ("revise_type", "revise_text", "revise_btn", "finalize_btn",
                  "reopen_btn", "final_image", "preview_state", "_do_revise",
                  "_do_finalize", "_do_reopen"):
            self.assertFalse(hasattr(self.app, n), n)


class TestNoPricingText(unittest.TestCase):

    def test_no_price_words_in_app(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        for w in ("免费额度", "价格", "计费", "¥", "元/次", "多少钱"):
            self.assertNotIn(w, src)
        self.assertIn('choices=["qwen", "seedream"]', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
