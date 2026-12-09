"""v59 内容底边对齐：④成品右列预览撑满 / 风格创作两行右列吃满。静态断言，零网络。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestLayoutV59(unittest.TestCase):
    def test_final_preview_col_classed(self):
        self.assertIn('with gr.Column(scale=7, min_width=420, elem_classes=["final_preview_col"]):', SRC)

    def test_final_preview_css(self):
        i = SRC.index("/* ===== v59 H1")
        block = SRC[i:SRC.index("}", SRC.index(".final_preview_col{", i)) + 1]
        self.assertIn("align-self:stretch!important", block)
        self.assertIn(".final_preview_col > .block{flex:1 1 auto!important;", SRC)
        self.assertIn(".final_preview_col .image-container{height:100%!important;", SRC)

    def test_style_prompt_fill(self):
        self.assertIn(".style_ref_col > .form:last-child{flex:1 1 auto!important;", SRC)
        self.assertIn(".style_ref_col > .form:last-child textarea{height:100%!important;min-height:82px!important;}", SRC)

    def test_child_status_bottom(self):
        self.assertIn(".child_ref_col > .form:last-child{margin-top:auto!important;}", SRC)

    def test_columns_no_height_100(self):
        i = SRC.index(".style_ref_col,.child_ref_col{")
        block = SRC[i:SRC.index("}", i) + 1]
        self.assertNotIn("height:100%", block)


if __name__ == "__main__":
    unittest.main()
