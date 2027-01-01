"""v82（124 号）：创作助手即首页 —— 主区第一个 Tab 内嵌面板 + 侧栏第一项。"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

APP_PATH = Path(__file__).resolve().parent.parent / "app.py"


class WiringTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = APP_PATH.read_text(encoding="utf-8")

    def test_import_line(self):
        self.assertIn("from agent.ui import build_agent_tab", self.source)

    def test_agent_tab_is_home(self):
        # v82：创作助手 = 主区第一个 Tab，默认选中，面板内嵌（不再 visible=False 的浮层）
        self.assertIn('with gr.Tabs(elem_id="main_tabs", selected="agent") as main_tabs:', self.source)
        self.assertIn('with gr.Tab("创作助手", id="agent"):', self.source)
        self.assertIn("build_agent_tab(", self.source)
        self.assertIn('storage_key="studio_agent_memory_v1"', self.source)
        self.assertLess(
            self.source.index('with gr.Tab("创作助手", id="agent"):'),
            self.source.index('with gr.Tab("智能调色", id="color"):'),
        )
        self.assertNotIn("gr.Tab(\"创作 Agent\"", self.source)

    def test_sidebar_agent_first(self):
        self.assertIn('nav_agent_btn = gr.Button(\n                "创作助手", elem_classes=["module-nav", "nav-agent", "active"]', self.source)
        self.assertIn("手动微调 · 高级模式", self.source)
        self.assertIn("sidebar-adv-title", self.source)
        self.assertIn("'创作助手','nav-agent'", self.source)

    def test_old_entries_removed(self):
        for word in (
            "agent_fab",
            "_first_visit",
            "agent_zoom",
            "agent_close",
            "quick_start_row",
            "ag-max",
            "agInWin",
            "studio_guide_seen_v1",
        ):
            self.assertNotIn(word, self.source, word)

    def test_blocks_config(self):
        import app as studio

        config = studio.app.get_config_file()
        # 配置里含 js 回调等不可直接序列化的对象，统一转字符串
        text = json.dumps(config, ensure_ascii=False, default=str)
        self.assertIn("agent_desk", text)
        self.assertIn("手动微调", text)

    def test_tune_jump_outputs_without_desk(self):
        start = self.source.index("def _tune_jump(")
        body = self.source[start:start + 1200]
        self.assertNotIn("gr.update(visible=False)", body)
        self.assertIn("outputs=[main_tabs, view_switcher, style_dropdown, style_in_img]", self.source)

    def test_enter_js_keeps_send(self):
        # Enter 发送保留；浮层开合 / ⤢ / 点外面关闭都删了
        self.assertIn("window.__studioChatEnter", self.source)
        self.assertIn("#agent_send", self.source)
        self.assertNotIn("__studioDeskOpen", self.source)

    def test_manual_and_float_bindings(self):
        # 129/132：顶栏「🛠 手动调试」进创作工坊单页；右下角悬浮球开「悬浮助手小窗」（131 起）
        self.assertIn('elem_id="agent_manual"', self.source)
        self.assertIn("outputs=[main_tabs, view_switcher]", self.source)
        self.assertNotIn("studio_steps", self.source)
        self.assertIn('elem_id="agent_float"', self.source)
        self.assertIn("agent_float.click(", self.source)
        self.assertIn("float_home.click(", self.source)
        self.assertIn('gr.update(elem_classes=["show-agent"])', self.source)


if __name__ == "__main__":
    unittest.main()
