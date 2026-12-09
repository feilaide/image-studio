"""v57 资产库高度自适应 / 空态 / 提示统一 / Toast 暖色化：静态断言，零网络。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


def _func_src(name: str) -> str:
    """截取顶层函数源码（到下一个顶层 def 为止）。"""
    i = SRC.index(f"def {name}(")
    j = SRC.find("\ndef ", i + 1)
    return SRC[i:j if j != -1 else len(SRC)]


class TestLayoutV57(unittest.TestCase):
    def test_lib_css(self):
        self.assertIn(".lib_gallery{height:auto!important;max-height:560px!important;}", SRC)
        self.assertIn(".lib_gallery .grid-wrap{", SRC)
        self.assertIn(".lib_empty{background:var(--is-inner)!important", SRC)

    def test_both_galleries_classed(self):
        self.assertEqual(SRC.count('elem_classes=["lib_gallery"]'), 3)  # 风格 / 元素 / 作品库

    def test_empty_markdown_wired(self):
        self.assertIn("style_grid_empty = gr.Markdown(", SRC)
        self.assertIn("elem_grid_empty = gr.Markdown(", SRC)
        self.assertIn("style_grid_wrap, style_detail_wrap, style_grid_empty]", SRC)
        self.assertIn("elem_grid_wrap, elem_detail_wrap, elem_grid_empty]", SRC)

    def test_no_warning_then_raise(self):
        for name in ("ai_auto_tune", "stylize_image"):
            body = _func_src(name)
            self.assertNotIn("raise gr.Error", body)
            self.assertIn("⚠️ 请先上传图片", body)

    def test_toast_css(self):
        self.assertIn("border-left:4px solid var(--is-accent)!important", SRC)
        self.assertIn(".toast-body.warning{border-left-color:#C9832F!important;}", SRC)
        self.assertIn(".toast-title-row{display:none!important;}", SRC)


if __name__ == "__main__":
    unittest.main()
