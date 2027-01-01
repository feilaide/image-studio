"""v59 内容底边对齐：风格创作右列吃满。静态断言，零网络。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestLayoutV59(unittest.TestCase):
    def test_style_prompt_fill(self):
        self.assertIn(".style_ref_col > .form:last-child{flex:1 1 auto!important;", SRC)
        self.assertIn(".style_ref_col > .form:last-child textarea{height:100%!important;min-height:82px!important;}", SRC)

    def test_columns_no_height_100(self):
        i = SRC.index(".style_ref_col{")
        block = SRC[i:SRC.index("}", i) + 1]
        self.assertNotIn("height:100%", block)


if __name__ == "__main__":
    unittest.main()
