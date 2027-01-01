"""v82（124 号）：首页默认就是创作助手，顶部「快速开始」命令条已删。"""
import unittest
from pathlib import Path

import app  # noqa: F401  (确保 app.py 可正常导入)

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestHomeIsAgent(unittest.TestCase):
    def test_main_tabs_default_agent(self):
        self.assertIn('with gr.Tabs(elem_id="main_tabs", selected="agent") as main_tabs:', SRC)
        self.assertIn('with gr.Tab("创作助手", id="agent"):', SRC)

    def test_quick_start_row_removed(self):
        self.assertNotIn("quick_start_row", SRC)
        for text in ("🖼 风格头像", "😂 梗图", "🧩 多格海报"):
            self.assertNotIn(text, SRC)
        for fn in ("_quick_style", "_quick_meme", "_quick_grid"):
            self.assertNotIn(fn, SRC)

    def test_no_forced_guidance(self):
        self.assertNotIn("gr.Modal", SRC)
        self.assertNotIn("wizard", SRC.lower())
        self.assertNotIn("auto_launch", SRC)

    def test_sidebar_shortcuts_remain(self):
        # 侧栏仍有三大模块入口（收在「手动微调 · 高级模式」下）
        for cls in ("nav-color", "nav-style", "nav-studio"):
            self.assertIn(cls, SRC)
        self.assertIn("手动微调 · 高级模式", SRC)


if __name__ == "__main__":
    unittest.main()
