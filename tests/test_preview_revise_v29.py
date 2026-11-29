"""v29 预览/对话迭代/定稿 + 多模型 max_refs 测试。零真实网络。"""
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
        ws = {}
        with mock.patch("modules.image_providers.generate_image", return_value=fake_img) as m_gen, \
             mock.patch.object(self.app, "_collect_refs", return_value=[]), \
             mock.patch.object(self.app.gr, "Info"), mock.patch.object(self.app.gr, "Warning"):
            img, status, new_ws, btn1, btn2 = self.app._do_preview(
                "格温", None, ["橘猫"], "总提示词", "qwen", ws,
            )
        self.assertIs(img, fake_img)
        self.assertEqual(new_ws["round"], 1)
        self.assertTrue(new_ws["has_preview"])
        self.assertEqual(new_ws["prompt"], "总提示词")
        self.assertFalse(ws.get("has_preview"))          # 原 state 不被就地修改
        self.assertEqual(m_gen.call_args.args[0], "qwen")
        self.assertEqual(m_gen.call_args.args[1], "总提示词")
        self.assertTrue(btn1.get("interactive"))

    def test_preview_empty_prompt_no_call(self):
        with mock.patch("modules.image_providers.generate_image") as m_gen, \
             mock.patch.object(self.app.gr, "Info"), mock.patch.object(self.app.gr, "Warning"):
            img, status, new_ws, _, _ = self.app._do_preview("A", None, [], "   ", "qwen", {})
        m_gen.assert_not_called()
        self.assertIn("⚠️", status)
        self.assertFalse(new_ws.get("has_preview", False))

    def test_revise_scene_calls_generate(self):
        fake = Image.new("RGB", (16, 16))
        ws = {"prompt": f"旧提示词，{_ANATOMY}。", "round": 1, "has_preview": True, "finalized": False}
        with mock.patch("modules.blueprint.revise_prompt", return_value="新提示词") as m_rev, \
             mock.patch("modules.image_providers.generate_image", return_value=fake) as m_gen, \
             mock.patch.object(self.app, "_collect_refs", return_value=[]), \
             mock.patch.object(self.app.gr, "Info"), mock.patch.object(self.app.gr, "Warning"):
            img, status, new_ws = self.app._do_revise(
                "改画面", "把猫移走", fake, "格温", None, [], "seedream", ws,
            )
        self.assertIs(img, fake)
        m_rev.assert_called_once()
        m_gen.assert_called_once()
        self.assertEqual(m_gen.call_args.args[1], "新提示词")
        self.assertEqual(new_ws["round"], 2)
        self.assertEqual(new_ws["prompt"], "新提示词")

    def test_revise_caption_no_generate(self):
        fake = Image.new("RGB", (16, 16))
        ws = {"prompt": "固定提示词", "round": 1, "has_preview": True}
        with mock.patch("modules.caption.draw_caption", return_value=fake) as m_cap, \
             mock.patch("modules.image_providers.generate_image") as m_gen, \
             mock.patch.object(self.app.gr, "Info"), mock.patch.object(self.app.gr, "Warning"):
            img, status, new_ws = self.app._do_revise(
                "改字幕", "底部加 BLG 加油", fake, "格温", None, [], "qwen", ws,
            )
        m_cap.assert_called_once()
        m_gen.assert_not_called()
        self.assertEqual(new_ws["prompt"], "固定提示词")   # 未改 prompt
        self.assertEqual(new_ws["round"], 2)

    def test_revise_without_preview(self):
        with mock.patch.object(self.app.gr, "Info"), mock.patch.object(self.app.gr, "Warning"), \
             mock.patch("modules.image_providers.generate_image") as m_gen:
            _, status, ws = self.app._do_revise("改画面", "x", None, "A", None, [], "qwen", {})
        m_gen.assert_not_called()
        self.assertIn("⚠️", status)

    def test_finalize_success(self):
        img = Image.new("RGB", (16, 16))
        ws = {"prompt": "p", "round": 2, "has_preview": True, "finalized": False}
        res = self.app._do_finalize(img, ws)
        self.assertEqual(len(res), 9)
        self.assertTrue(res[0]["visible"])
        self.assertIs(res[0]["value"], img)
        self.assertTrue(res[2]["finalized"])
        self.assertFalse(res[3].get("interactive"))
        self.assertTrue(res[6]["visible"])          # reopen 显示
        self.assertTrue(res[7].get("interactive"))  # 保存可点
        self.assertTrue(res[8].get("interactive"))

    def test_finalize_without_preview(self):
        res = self.app._do_finalize(None, {})
        self.assertEqual(len(res), 9)
        self.assertFalse(res[0]["visible"])
        self.assertIn("⚠️", res[1])

    def test_reopen(self):
        ws = {"prompt": "p", "round": 2, "has_preview": True, "finalized": True}
        res = self.app._do_reopen(ws)
        self.assertEqual(len(res), 8)
        self.assertFalse(res[0]["finalized"])
        self.assertTrue(res[1].get("interactive"))   # preview 按钮解锁
        self.assertFalse(res[4]["visible"])          # reopen 隐藏
        self.assertFalse(res[5]["visible"])          # 成品隐藏
        self.assertFalse(res[6].get("interactive"))

    def test_old_caption_ui_gone(self):
        for n in ("meme_out", "meme_gen_btn", "cap_text", "cap_style", "cap_apply_btn",
                  "cap_save_btn", "cap_status", "cap_result", "_do_caption"):
            self.assertFalse(hasattr(self.app, n), n)

    def test_preview_ui_present(self):
        for n in ("provider_dd", "preview_btn", "preview_image", "revise_type", "revise_text",
                  "revise_btn", "finalize_btn", "reopen_btn", "round_text", "final_image",
                  "preview_state"):
            self.assertTrue(hasattr(self.app, n), n)


class TestNoPricingText(unittest.TestCase):

    def test_no_price_words_in_app(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        for w in ("免费额度", "价格", "计费", "¥", "元/次", "多少钱"):
            self.assertNotIn(w, src)
        self.assertIn('choices=["qwen", "seedream"]', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
