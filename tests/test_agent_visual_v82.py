"""v82-2（125 号）：创作助手视觉升级的源码断言（不启浏览器）。"""

from __future__ import annotations

import unittest
from pathlib import Path

from agent import ui

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "agent" / "ui.py").read_text(encoding="utf-8")


class VisualV82Test(unittest.TestCase):
    def test_css_language(self):
        self.assertIn("font-size:30px;font-weight:700;color:#17324d", SRC)
        self.assertIn("#agent_chips{display:grid!important;grid-template-columns:repeat(3", SRC)
        self.assertIn('content:"✦ 风格头像"', SRC)
        self.assertIn('content:"😂 梗图"', SRC)
        self.assertIn('content:"🎞 调色 / 换画风"', SRC)
        self.assertIn("radial-gradient(closest-side,rgba(62,140,201,.10)", SRC)

    def test_chip_labels_unchanged(self):
        with ui.gr.Blocks():
            panel = ui.build_agent_tab()
        self.assertEqual(panel["chip1"].value, "做一张水彩头像")
        self.assertEqual(panel["chip2"].value, "来张梗图")
        self.assertEqual(panel["chip3"].value, "把这张图调成电影感")

    def test_hint_component(self):
        with ui.gr.Blocks():
            panel = ui.build_agent_tab()
        hint = panel["agent_hint"]
        self.assertIsInstance(hint, ui.gr.Markdown)
        self.assertEqual(hint.elem_id, "agent_hint")
        self.assertIn("Enter 发送", hint.value)
        self.assertIn("Shift+Enter 换行", hint.value)

    def test_hint_hidden_on_empty(self):
        self.assertIn("#agent_chat_col:has(#agent_empty) #agent_hint{display:none!important}", SRC)

    def test_old_visual_anchors_kept(self):
        # 旧测试依赖的锚点不能被这轮视觉改动弄丢
        self.assertIn("width:min(660px, 92%)", SRC)
        self.assertIn('#agent_send::after{content:"↑"', SRC)


if __name__ == "__main__":
    unittest.main()
