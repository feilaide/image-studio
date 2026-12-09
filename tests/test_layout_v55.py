"""v55 详情限高与上传区重排：静态断言，零网络。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestLayoutV55(unittest.TestCase):
    def test_detail_images_limited(self):
        self.assertEqual(SRC.count('elem_classes=["lib_detail_img"]'), 3)  # 风格 / 元素 / 作品库
        self.assertIn("v55 E1", SRC)
        self.assertIn("max-height:min(58vh,620px)!important", SRC)

    def test_file_compact_all(self):
        self.assertEqual(SRC.count('elem_classes=["file_compact"]'), 5)
        self.assertIn("v55 E3", SRC)
        self.assertIn("max-height:170px!important", SRC)

    def test_style_two_rows(self):
        self.assertIn('elem_classes=["style_create_row"]', SRC)
        self.assertIn('elem_classes=["style_child_row"]', SRC)
        # 第二行不再只有一个 Column：两行都含 scale=1 的右列
        i = SRC.index('with gr.Row(elem_classes=["style_child_row"]):')
        seg = SRC[i:i + 3000]
        self.assertIn("scale=1", seg)

    def test_child_status_in_right_column(self):
        i = SRC.index("child_gen_btn = gr.Button(")
        j = SRC.index("child_status = gr.Textbox(")
        self.assertLess(i, j)


if __name__ == "__main__":
    unittest.main()
