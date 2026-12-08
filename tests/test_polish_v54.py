"""v54 交互细节一致性：静态断言，零网络。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestPolishV54(unittest.TestCase):
    def test_run_button_feedback(self):
        self.assertIn("def _run_or_warn(", SRC)
        self.assertIn("请先上传图片再开始处理", SRC)
        self.assertIn("run_btn.click(_run_or_warn", SRC)

    def test_dropdown_css(self):
        self.assertIn("v54 D2", SRC)
        self.assertIn("max-height:320px!important", SRC)
        self.assertIn("text-overflow:ellipsis!important", SRC)
        self.assertIn('ul.options li.selected', SRC)

    def test_accordion_css(self):
        self.assertIn("v54 D3", SRC)
        self.assertIn("min-height:44px!important", SRC)
        self.assertIn(".accordion .content{padding-top:10px!important;}", SRC)
        self.assertIn(".gr-accordion .label-wrap", SRC)

    def test_image_empty_css(self):
        self.assertIn("v54 D5", SRC)
        self.assertIn("border:1px dashed var(--is-line2)!important", SRC)

    def test_nav_active_style_exists(self):
        self.assertIn("button.module-nav.active", SRC)


if __name__ == "__main__":
    unittest.main()
