"""v30 设计区重构：分层提示词 / 对话改词 / 比例透传 测试。零真实联网。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import PIL.Image as Image

import gradio as gr
gr.Blocks.launch = lambda *a, **k: None

import app


class TestDesignAiPrompt(unittest.TestCase):

    def test_role_uses_role_system(self):
        with mock.patch.object(app.ark_chat, "call_ark_chat", return_value="角色提示词") as m:
            out = app._design_ai_prompt("role", None, "蓝粉格温", "温柔")
        self.assertEqual(out, "角色提示词")
        system = m.call_args.kwargs["system_prompt"]
        self.assertIn("面容", system)
        self.assertIn("定妆", system)

    def test_scene_uses_scene_system(self):
        with mock.patch.object(app.ark_chat, "call_ark_chat", return_value="场景提示词") as m:
            app._design_ai_prompt("scene", None, "训练室", "")
        self.assertIn("环境空间", m.call_args.kwargs["system_prompt"])

    def test_elem_uses_elem_system(self):
        with mock.patch.object(app.ark_chat, "call_ark_chat", return_value="元素提示词") as m:
            app._design_ai_prompt("elem", None, "橘猫玩偶", "")
        self.assertIn("主体造型", m.call_args.kwargs["system_prompt"])

    def test_user_prompt_contains_idea_and_extra(self):
        with mock.patch.object(app.ark_chat, "call_ark_chat", return_value="x") as m:
            app._design_ai_prompt("role", None, "一句话想法", "补充描述")
        up = m.call_args.kwargs["user_prompt"]
        self.assertIn("用户的想法：一句话想法", up)
        self.assertIn("补充描述：补充描述", up)

    def test_fallback_keeps_idea_and_extra(self):
        with mock.patch.object(app.ark_chat, "call_ark_chat", return_value=None):
            out = app._design_ai_prompt("role", None, "想法A", "补充B")
        self.assertEqual(out, "想法A｜补充B")

    def test_no_text_direction_default(self):
        with mock.patch.object(app.ark_chat, "call_ark_chat", return_value="x") as m:
            app._design_ai_prompt("scene", None, "", "")
        self.assertIn("没给文字方向", m.call_args.kwargs["user_prompt"])

    def test_refs_become_multimodal(self):
        tmp = Path(tempfile.mkdtemp()) / "a.png"
        Image.new("RGB", (8, 8)).save(tmp)
        with mock.patch.object(app.ark_chat, "call_ark_chat", return_value="x") as m:
            app._design_ai_prompt("role", [str(tmp)], "想法", "")
        extra = m.call_args.kwargs["extra_user_content"]
        self.assertIsInstance(extra, list)
        self.assertTrue(extra[0]["image_url"]["url"].startswith("data:image/"))


class TestDesignRevise(unittest.TestCase):

    def test_normal(self):
        with mock.patch.object(app.ark_chat, "call_ark_chat", return_value="改后的提示词") as m:
            out = app._design_revise("role", "原提示词", "裙子换深蓝")
        self.assertEqual(out, "改后的提示词")
        up = m.call_args.kwargs["user_prompt"]
        self.assertIn("原提示词", up)
        self.assertIn("裙子换深蓝", up)

    def test_none_falls_back(self):
        with mock.patch.object(app.ark_chat, "call_ark_chat", return_value=None):
            out = app._design_revise("role", "原提示词", "改一下")
        self.assertEqual(out, "原提示词")

    def test_empty_suggestion_returns_current(self):
        with mock.patch.object(app.ark_chat, "call_ark_chat") as m:
            out = app._design_revise("role", "原提示词", "   ")
        self.assertEqual(out, "原提示词")
        m.assert_not_called()

    def test_empty_current_returns_empty(self):
        with mock.patch.object(app.ark_chat, "call_ark_chat") as m:
            self.assertEqual(app._design_revise("scene", "", "改"), "")
        m.assert_not_called()

    def test_exception_falls_back(self):
        with mock.patch.object(app.ark_chat, "call_ark_chat", side_effect=RuntimeError("boom")):
            self.assertEqual(app._design_revise("elem", "原提示词", "改"), "原提示词")


class TestDesignGen(unittest.TestCase):

    def test_size_passed_and_refs_converted(self):
        tmp = Path(tempfile.mkdtemp()) / "b.png"
        Image.new("RGB", (8, 8)).save(tmp)
        fake = Image.new("RGB", (16, 16))
        with mock.patch.object(app.meme_single, "generate_single", return_value=fake) as m:
            out = app._design_gen("提示词", [str(tmp)], "1536x2048")
        self.assertIs(out, fake)
        kwargs = m.call_args.kwargs
        self.assertEqual(kwargs["size"], "1536x2048")
        self.assertEqual(len(kwargs["extra_refs"]), 1)
        self.assertIsInstance(kwargs["extra_refs"][0], Image.Image)
        self.assertIsNone(kwargs["role_img"])

    def test_default_size(self):
        with mock.patch.object(app.meme_single, "generate_single", return_value=Image.new("RGB", (4, 4))) as m:
            app._design_gen("p", None)
        self.assertEqual(m.call_args.kwargs["size"], "2K")


class TestThinWrappers(unittest.TestCase):

    def test_kind_passed(self):
        for fn, kind in ((app._role_ai_prompt, "role"), (app._scene_ai_prompt, "scene"),
                         (app._elem_ai_prompt, "elem")):
            with mock.patch.object(app, "_design_ai_prompt", return_value="x") as m:
                fn(None, "idea", "extra")
            self.assertEqual(m.call_args.args[0], kind)


class TestDesignUiStructure(unittest.TestCase):

    def test_new_widgets_present(self):
        for prefix in ("rd", "sd", "ed"):
            for suffix in ("_refs", "_idea", "_extra", "_ai_prompt", "_prompt",
                           "_revise", "_revise_btn", "_ratio", "_gen_btn", "_save_name"):
                self.assertTrue(hasattr(app, f"{prefix}{suffix}"), f"{prefix}{suffix}")

    def test_only_one_editable_prompt_box_per_zone(self):
        import inspect
        src = inspect.getsource(app)
        # 三个终版框统一文案，旧的「生成提示词」标签已不存在
        self.assertEqual(src.count('label="终版提示词（可手动编辑）"'), 3)
        self.assertNotIn('label="生成提示词"', src)

    def test_ratio_choices(self):
        self.assertEqual(app.rd_ratio.value, "1536x2048")
        self.assertEqual(app.sd_ratio.value, "2048x1152")
        self.assertEqual(app.ed_ratio.value, "2048x2048")

    def test_no_pricing_text(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        for w in ("免费额度", "计费", "¥", "元/次"):
            self.assertNotIn(w, src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
