"""v53 静默失败清零与①准备归位：静态断言，零网络。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestFeedbackV53(unittest.TestCase):
    def test_design_revise_warns_on_empty(self):
        i = SRC.index("def _design_revise(")
        j = SRC.index("def _design_ai_prompt(")
        body = SRC[i:j] if j > i else SRC[i:i + 1200]
        self.assertIn("gr.Warning(", body)
        self.assertIn("还没有提示词", body)
        self.assertIn("修改建议", body)

    def test_prepare_right_order(self):
        preview = SRC.index("char_preview = gr.Image(")
        save = SRC.index("prepare_role_save_btn = gr.Button(")
        status = SRC.index("prepare_status = gr.Textbox(")
        self.assertLess(preview, save)
        self.assertLess(save, status)

    def test_prepare_left_has_no_save(self):
        card = SRC.index('gr.Markdown("#### 👤 主角"')
        preview = SRC.index("char_preview = gr.Image(")
        self.assertNotIn("prepare_role_save_btn", SRC[card:preview])
        self.assertNotIn("prepare_status = gr.Textbox(", SRC[card:preview])


if __name__ == "__main__":
    unittest.main()
