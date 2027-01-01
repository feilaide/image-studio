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
        # 132：三个设计区的参考图上传框已删，只剩「新建风格」一个
        self.assertEqual(SRC.count('elem_classes=["file_compact"]'), 1)
        self.assertIn("v55 E3", SRC)
        self.assertIn("max-height:170px!important", SRC)

    def test_style_single_row(self):
        self.assertIn('elem_classes=["style_create_row"]', SRC)
        # 子风格延展那一行已删（132）
        self.assertNotIn('elem_classes=["style_child_row"]', SRC)
        i = SRC.index('with gr.Row(elem_classes=["style_create_row"]):')
        seg = SRC[i:i + 3000]
        self.assertIn("scale=1", seg)


if __name__ == "__main__":
    unittest.main()
