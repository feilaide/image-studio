"""v56 总览网格自动列数 + 风格创作第一行配平：静态断言，零网络。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestLayoutV56(unittest.TestCase):
    def test_grid_autofill(self):
        self.assertIn("repeat(auto-fill,minmax(200px,1fr))!important", SRC)
        self.assertIn("aspect-ratio:1/1!important", SRC)
        self.assertIn("grid-auto-rows:auto!important", SRC)

    def test_both_libraries(self):
        self.assertIn("#style_browser_view .grid-container", SRC)
        self.assertIn("#elem_browser_view .grid-container", SRC)
        self.assertIn("#style_browser_view .thumbnail-lg", SRC)
        self.assertIn("#elem_browser_view .thumbnail-lg", SRC)

    def test_buttons_in_left_column(self):
        order = [SRC.index("new_style_name = gr.Textbox("),
                 SRC.index("new_style_ai_btn = gr.Button("),
                 SRC.index("new_style_refs = gr.File("),
                 SRC.index("new_style_manual_prompt = gr.Textbox(")]
        self.assertEqual(order, sorted(order))
        i = SRC.index('label="风格 Prompt"')
        self.assertIn("lines=3", SRC[i:i + 160])

    def test_status_after_row(self):
        i = SRC.index('with gr.Row(elem_classes=["style_create_row"]):')
        j = SRC.index("new_style_status = gr.Textbox(")
        k = SRC.index('with gr.Row(elem_classes=["style_child_row"]):')
        self.assertLess(i, j)
        self.assertLess(j, k)


if __name__ == "__main__":
    unittest.main()
