"""131 号（v83-3）：手动页悬浮助手小窗 + 新手引导收口。"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import gradio as gr

from agent import ui

ROOT = Path(__file__).resolve().parent.parent
APP_SRC = (ROOT / "app.py").read_text(encoding="utf-8")
UI_SRC = (ROOT / "agent" / "ui.py").read_text(encoding="utf-8")
KB_SRC = (ROOT / "agent" / "kb.py").read_text(encoding="utf-8")


class SendChainKeysTest(unittest.TestCase):
    """小窗「发过去」必须复用与 chat_send 完全相同的发送链。"""

    @classmethod
    def setUpClass(cls):
        with gr.Blocks():
            cls.parts = ui.build_agent_tab()

    def test_six_new_keys(self):
        for key in (
            "send_fn", "send_inputs", "send_outputs",
            "confirm_fn", "confirm_inputs", "confirm_outputs",
        ):
            self.assertIn(key, self.parts)

    def test_fn_identity(self):
        self.assertIs(self.parts["send_fn"], ui._on_chat)
        self.assertIs(self.parts["confirm_fn"], ui._on_confirm)

    def test_output_lengths_match(self):
        # 130 之后 _chat_outputs / _confirm_outputs 已含 tune_box，这里用返回值长度对齐
        self.assertEqual(len(self.parts["send_outputs"]), 11)
        self.assertEqual(len(self.parts["confirm_outputs"]), 9)
        self.assertEqual(len(self.parts["send_inputs"]), 6)

    def test_mock_chat_runs_offline(self):
        import tempfile

        from agent.runtime import AgentRuntime

        with tempfile.TemporaryDirectory() as tmp:
            def factory(**kwargs):
                return AgentRuntime(
                    runs_root=Path(tmp) / "runs",
                    outputs_dir=Path(tmp) / "outputs",
                    mock=True,
                )

            with patch("agent.ui.AgentRuntime", side_effect=factory):
                out = ui._on_chat("做一张水彩头像", [], "风格化", True, None, {})

        self.assertEqual(len(out), len(self.parts["send_outputs"]))
        self.assertTrue(out[10])


class FloatPanelSourceTest(unittest.TestCase):
    def test_panel_and_bindings(self):
        for marker in (
            'elem_id="agent_float_panel"',
            'elem_id="agent_float_in"',
            'elem_id="agent_float_send"',
            'elem_id="agent_float_home"',
            'elem_id="agent_float_close"',
            "float_send.click(",
            "float_home.click(",
            "float_close.click(",
            '_agent_panel["send_fn"]',
            '_agent_panel["confirm_fn"]',
        ):
            self.assertIn(marker, APP_SRC, marker)

    def test_panel_css(self):
        css = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn("#agent_float_panel{position:fixed!important", css)
        self.assertIn("body:has(#view_switcher.show-agent) #agent_float_panel{display:none!important}", css)
        self.assertIn("@media (max-width:700px){", css)

    def test_float_send_clicked_before_then_chain(self):
        # 事件顺序：先 .click 再链式 .then，不能另起一个 click
        idx = APP_SRC.index("float_send.click(")
        tail = APP_SRC[idx:idx + 900]
        self.assertIn(".then(", tail)
        self.assertGreaterEqual(tail.count(".then("), 2)


class NewbieCapsTest(unittest.TestCase):
    def test_caps_html(self):
        self.assertIn("ag-caps", UI_SRC)
        for text in ("说需求直接出图", "组图 / 字幕", "联网找梗", "不满意 → 左栏「细节调试」点着改"):
            self.assertIn(text, UI_SRC)

    def test_caps_css(self):
        self.assertIn(".ag-caps{display:flex", UI_SRC)

    def test_chip_labels_unchanged(self):
        with gr.Blocks():
            parts = ui.build_agent_tab()
        self.assertEqual(parts["chip1"].value, "做一张水彩头像")
        self.assertEqual(parts["chip2"].value, "来张梗图")
        self.assertEqual(parts["chip3"].value, "把这张图调成电影感")

    def test_adv_bar_copy(self):
        self.assertIn("手动微调 · 高级模式", APP_SRC)
        self.assertIn("右下角 ✦ 也能问一句", APP_SRC)

    def test_kb_mentions_new_entries(self):
        self.assertIn("🎛 去手动微调", KB_SRC)
        self.assertIn("细节调试", KB_SRC)
        self.assertIn("右下角 ✦ 创作助手", KB_SRC)


if __name__ == "__main__":
    unittest.main()
