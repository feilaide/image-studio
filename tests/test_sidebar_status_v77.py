"""v77 小修：侧栏计数实值 / 隐藏 Gradio 原生页脚 / 快速开始文案指向左侧栏。"""
import unittest
from pathlib import Path

import app  # noqa: F401  (确保 app.py 可正常导入)
from modules import elements, style_lab

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestSidebarStatusV77(unittest.TestCase):
    def test_counts_computed_at_build(self):
        self.assertIn("nav_style_n = len(style_lab.list_styles())", SRC)
        self.assertIn("nav_elem_n = len(elements.list_elements())", SRC)
        self.assertIn('<span id="nav-style-count">{nav_style_n}</span>', SRC)
        self.assertIn('<span id="nav-elem-count">{nav_elem_n}</span>', SRC)
        # 不再保留 "-" 占位
        self.assertNotIn('<span id="nav-style-count">-</span>', SRC)
        self.assertNotIn('<span id="nav-elem-count">-</span>', SRC)

    def test_counts_are_positive(self):
        self.assertGreaterEqual(len(style_lab.list_styles()), 8)
        self.assertGreaterEqual(len(elements.list_elements()), 1)

    def test_gradio_footer_hidden(self):
        self.assertIn("footer{display:none!important}", SRC)

    def test_sidebar_has_agent_first(self):
        # v82：快速开始文案随命令条一起删；侧栏第一项是创作助手
        self.assertNotIn("不选也行，直接点左侧模块。", SRC)
        self.assertIn("nav_agent_btn = gr.Button(", SRC)
        self.assertIn('"nav-agent", "active"', SRC)


if __name__ == "__main__":
    unittest.main()