"""v52 保存流程归位：静态断言，零网络。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestFlowV52(unittest.TestCase):
    def test_outputs_removed_from_ui(self):
        self.assertNotIn("保存到 outputs", SRC)
        self.assertEqual(SRC.count('"💾 保存图片"'), 3)

    def test_saved_local_message(self):
        self.assertGreaterEqual(SRC.count("已保存到本地"), 3)

    def test_save_button_semantics(self):
        # 132：设计页的「保存为角色 / 保存进元素库」随页面删除，改用定妆图折叠组
        self.assertIn('"💾 保存为主角"', SRC)
        self.assertNotIn('"💾 保存为角色"', SRC)
        self.assertNotIn('"💾 保存进元素库"', SRC)

    def test_new_style_refs_note(self):
        i = SRC.index("new_style_refs = gr.File(")
        j = SRC.index("new_style_manual_prompt = gr.Textbox(")
        self.assertIn("可多选，1~N 张参考图", SRC[i:j])


if __name__ == "__main__":
    unittest.main()
