"""v52 设计区保存流程归位：静态断言，零网络。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestFlowV52(unittest.TestCase):
    def test_save_name_moved_to_right(self):
        pairs = [
            ("rd", "rd_preview = gr.Image(", "rd_save_name = gr.Textbox(", "rd_save_btn = gr.Button("),
            ("sd", "sd_preview = gr.Image(", "sd_save_name = gr.Textbox(", "sd_save_btn = gr.Button("),
            ("ed", "ed_preview = gr.Image(", "ed_save_name = gr.Textbox(", "ed_save_btn = gr.Button("),
        ]
        for prefix, preview, name, btn in pairs:
            i_p, i_n, i_b = SRC.index(preview), SRC.index(name), SRC.index(btn)
            self.assertLess(i_p, i_n)
            self.assertLess(i_n, i_b)
            # 左栏末尾是生成按钮，名称已在右栏
            gen = SRC.index(f"{prefix}_gen_btn = gr.Button(")
            self.assertLess(gen, i_n)

    def test_outputs_removed_from_ui(self):
        self.assertNotIn("保存到 outputs", SRC)
        self.assertEqual(SRC.count('"💾 保存图片"'), 3)

    def test_saved_local_message(self):
        self.assertGreaterEqual(SRC.count("已保存到本地"), 3)

    def test_save_button_semantics(self):
        self.assertIn('"💾 保存为角色"', SRC)
        self.assertGreaterEqual(SRC.count('"💾 保存进元素库"'), 2)

    def test_new_style_refs_note(self):
        i = SRC.index("new_style_refs = gr.File(")
        j = SRC.index("new_style_manual_prompt = gr.Textbox(")
        self.assertIn("可多选，1~N 张参考图", SRC[i:j])


if __name__ == "__main__":
    unittest.main()
