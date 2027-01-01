"""127 号（v82-4）：真实 / 演练模式显式化 + 手动微调收口。"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

from agent import kb, ui

ROOT = Path(__file__).resolve().parent.parent
APP_SRC = (ROOT / "app.py").read_text(encoding="utf-8")
UI_SRC = (ROOT / "agent" / "ui.py").read_text(encoding="utf-8")
KB_SRC = (ROOT / "agent" / "kb.py").read_text(encoding="utf-8")


class ModeLabelTest(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(ui.mode_label(True), "○ 演练模式")
        self.assertEqual(ui.mode_label(False), "● 真实模式")


class DefaultMockTest(unittest.TestCase):
    def test_no_models(self):
        with patch("agent.policy.available_models", return_value=[]):
            self.assertTrue(ui.default_mock())

    def test_has_image_model(self):
        with patch("agent.policy.available_models", return_value=["seedream-4.0"]):
            self.assertFalse(ui.default_mock())

    def test_only_chat_model(self):
        with patch("agent.policy.available_models", return_value=["ark-chat"]):
            self.assertTrue(ui.default_mock())

    def test_policy_error_falls_back_to_mock(self):
        with patch("agent.policy.available_models", side_effect=RuntimeError("boom")):
            self.assertTrue(ui.default_mock())


class ToggleModeTest(unittest.TestCase):
    def test_toggle_from_mock(self):
        mock_update, label_update = ui.toggle_mode(True)
        self.assertIs(mock_update["value"], False)
        self.assertEqual(label_update["value"], "● 真实模式")

    def test_toggle_from_real(self):
        mock_update, label_update = ui.toggle_mode(False)
        self.assertIs(mock_update["value"], True)
        self.assertEqual(label_update["value"], "○ 演练模式")


class PanelTest(unittest.TestCase):
    def setUp(self):
        with ui.gr.Blocks():
            self.parts = ui.build_agent_tab()

    def test_mock_default(self):
        self.assertEqual(self.parts["mock"].value, ui.default_mock())
        self.assertIn("演练模式", self.parts["mock"].label)

    def test_chat_tune_label(self):
        self.assertEqual(self.parts["chat_tune"].value, "🎛 去手动微调")

    def test_drawer_title(self):
        self.assertIn("#### 手动微调", UI_SRC)


class SourceTest(unittest.TestCase):
    def test_mode_button_wired(self):
        self.assertIn('elem_id="agent_mode"', APP_SRC)
        self.assertIn("toggle_mode", APP_SRC)
        self.assertIn("_agent_panel[\"mock\"].change(", APP_SRC)

    def test_adv_bar_in_three_tabs(self):
        self.assertIn("def _adv_bar():", APP_SRC)
        self.assertIn("back-to-agent", APP_SRC)
        for name in ("back_agent_color", "back_agent_style", "back_agent_studio"):
            self.assertIn(f"{name} = _adv_bar()", APP_SRC)
            self.assertIn(f"{name}.click(", APP_SRC)

    def test_kb_copy(self):
        self.assertIn("🎛 去手动微调", KB_SRC)
        self.assertNotIn("去细节区微调", KB_SRC)
        self.assertIn("顶栏那枚", KB_SRC)

    def test_kb_entry_still_answerable(self):
        text = kb.answer("演练模式是什么？")
        self.assertIn("演练", text)


if __name__ == "__main__":
    unittest.main()
