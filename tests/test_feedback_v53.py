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

    def test_prepare_group_order(self):
        # 132：定妆图小组收进折叠 Accordion，顺序 图 → 名称 → 保存 → 状态
        img = SRC.index("prepare_role_img = gr.Image(")
        name = SRC.index("prepare_role_name = gr.Textbox(")
        save = SRC.index("prepare_role_save_btn = gr.Button(")
        status = SRC.index("prepare_status = gr.Textbox(")
        self.assertLess(img, name)
        self.assertLess(name, save)
        self.assertLess(save, status)


if __name__ == "__main__":
    unittest.main()
