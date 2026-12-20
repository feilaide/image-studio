"""A1-4b / A4-2 接线测试：从「创作 Agent Tab」改成「全屏对话层」。"""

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

    def test_fullscreen_desk(self):
        # A4-2：功能区不再有 Agent Tab，面板改挂到全屏对话层
        self.assertIn('elem_id="agent_desk"', self.source)
        self.assertIn("build_agent_tab(", self.source)
        # A4-4：记忆 Store 放在对话层外面（隐藏层里的 BrowserState 页面加载时不会被 hydration）
        self.assertIn('storage_key="studio_agent_memory_v1"', self.source)
        self.assertNotIn('gr.Tab("创作 Agent"', self.source)

    def test_sidebar_has_no_agent(self):
        self.assertNotIn("nav_agent_btn", self.source)
        self.assertNotIn('selected="agent"', self.source)

    def test_nav_sync_pairs(self):
        for line in self.source.splitlines():
            if "var pairs=" in line:
                self.assertNotIn("创作 Agent", line)
                self.assertNotIn("nav-agent", line)
                return
        self.fail("NAV_SYNC_JS 里找不到 pairs 行")

    def test_blocks_config(self):
        import app as studio

        config = studio.app.get_config_file()
        # 配置里含 js 回调等不可直接序列化的对象，统一转字符串
        text = json.dumps(config, ensure_ascii=False, default=str)
        self.assertIn("agent_desk", text)
        self.assertIn("创作草稿", text)

    def test_a47_command_bar_and_first_visit(self):
        # A4-7：入口从右下角方框改底部居中命令条；右下角欢迎卡整块删掉
        self.assertIn("说说你想做的图，或问问功能怎么用", self.source)
        self.assertNotIn("agent_welcome", self.source)
        self.assertIn("#agent_fab::before", self.source)
        self.assertIn("width:min(520px, calc(100vw - 48px))", self.source)
        # 首次进站直接开对话层，关掉后记住已读
        self.assertIn("app.load(_first_visit", self.source)
        # 102：窗口态遮罩压到 .20
        self.assertIn("rgba(23,52,80,.20)", self.source)

    def test_a102_window_mode_and_zoom(self):
        # 102：对话层默认是居中窗口（980×720），可切铺满
        self.assertIn("min(980px,calc(100vw - 72px))", self.source)
        self.assertIn("min(720px,calc(100vh - 72px))", self.source)
        self.assertIn("agInWin", self.source)
        self.assertIn("#agent_desk.ag-max", self.source)
        self.assertIn('elem_id="agent_zoom"', self.source)
        self.assertIn("classList.toggle('ag-max'", self.source)


if __name__ == "__main__":
    unittest.main()
