"""129 号（v83-1）：创作助手独立门户 —— 隐藏侧栏 / 🛠 手动调试 / 悬浮球回助手。"""

from __future__ import annotations

import unittest
from pathlib import Path

import app

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class PortalSourceTest(unittest.TestCase):
    def test_view_switcher_starts_in_portal(self):
        self.assertIn('elem_id="view_switcher", elem_classes=["show-agent"]', SRC)
        self.assertIn('with gr.Tabs(elem_id="main_tabs", selected="agent") as main_tabs:', SRC)

    def test_sidebar_hidden_rules(self):
        text = app.CUSTOM_CSS
        self.assertIn("body:has(#view_switcher.show-agent) .sidebar", text)
        self.assertIn("display:none!important", text)
        self.assertIn("body:has(#view_switcher.show-agent) #view_switcher", text)
        self.assertIn("body:has(#view_switcher.show-agent) #agent_float", text)

    def test_float_and_manual_css(self):
        text = app.CUSTOM_CSS
        self.assertIn("#agent_float{position:fixed!important", text)
        self.assertIn("border-radius:999px!important", text)
        self.assertIn("#agent_manual{", text)
        self.assertIn("@media (max-width:700px){", text)

    def test_every_agent_jump_restores_portal_class(self):
        for line in SRC.splitlines():
            stripped = line.strip()
            if stripped.startswith("#") or 'selected="agent"' not in line:
                continue
            if "gr.Tabs(" in line:
                continue  # Tab 初始化那行，门户态由 view_switcher 初始 class 给出
            self.assertIn('show-agent', line, line)

    def test_back_bindings(self):
        self.assertIn(
            'return gr.update(selected="agent"), gr.update(elem_classes=["show-agent"])', SRC
        )
        # 131 起悬浮球改成开小窗，回助手由小窗里的「回到创作助手」按钮复用 _back_to_agent
        self.assertIn("float_home.click(", SRC)
        self.assertIn("_back_to_agent() +", SRC)
        self.assertIn("nav_agent_btn.click(_back_to_agent", SRC)

    def test_manual_button_jump(self):
        self.assertIn('elem_id="agent_manual"', SRC)
        self.assertIn(
            'gr.update(selected="studio"),\n            gr.update(elem_classes=[]),\n'
            '            gr.update(selected="step_prepare"),',
            SRC,
        )
        self.assertIn("outputs=[main_tabs, view_switcher, studio_steps]", SRC)

    def test_asset_views_keep_show_classes(self):
        # 资产库三条路径不能被这轮改动带偏
        for cls in ('"show-style"', '"show-elem"', '"show-works"'):
            self.assertIn(cls, SRC)


if __name__ == "__main__":
    unittest.main()
