"""v75 风格结果原图/成品对照：只做展示，不改生成通路。"""
import unittest
from pathlib import Path

import app

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestStyleCompareV75(unittest.TestCase):
    def test_widgets_exist_and_hidden_by_default(self):
        for name in ("style_compare_acc", "style_before_img", "style_after_img"):
            self.assertIn(name, SRC)
        start = SRC.index('gr.Accordion("🔍 原图 / 成品对比"')
        acc_block = SRC[start:SRC.index("style_status = gr.Textbox(", start)]
        self.assertIn("visible=False", acc_block)
        self.assertEqual(acc_block.count("gr.Image("), 2)
        self.assertIn('label="原图"', acc_block)
        self.assertIn('label="成品"', acc_block)
        self.assertIn("interactive=False", acc_block)

    def test_update_hides_on_bad_inputs(self):
        img = object()
        for before, after, status in ((None, img, "✅ ok"),
                                      (img, None, "✅ ok"),
                                      (img, img, "❌ fail"),
                                      (img, img, ""),
                                      (img, img, None)):
            out = app._style_compare_update(before, after, status)
            self.assertEqual(len(out), 3)
            self.assertIs(out[0].get("visible"), False)

    def test_update_shows_on_success(self):
        before, after = object(), object()
        acc, got_before, got_after = app._style_compare_update(before, after, "✅ 已生成")
        self.assertIs(acc.get("visible"), True)
        self.assertIs(got_before, before)
        self.assertIs(got_after, after)

    def test_wiring_and_hide_on_input_change(self):
        start = SRC.index("        _style_compare_update,\n")
        block = SRC[start:SRC.index("style_in_img.change(", start)]
        self.assertIn("inputs=[style_in_img, style_out_img, style_status]", block)
        self.assertIn(
            "outputs=[style_compare_acc, style_before_img, style_after_img]", block)
        self.assertIn(
            "style_in_img.change(_hide_style_compare, outputs=[style_compare_acc])", SRC)
        self.assertNotIn("stylize_image", block)

    def test_hide_helper(self):
        out = app._hide_style_compare()
        self.assertIs(out.get("visible"), False)

    def test_larger_compare_images_and_centered_cards(self):
        start = SRC.index("style_before_img = gr.Image(")
        block = SRC[start:SRC.index("style_status = gr.Textbox(", start)]
        self.assertEqual(block.count("height=200"), 2)
        self.assertNotIn("height=180", block)

        css_start = SRC.index('CUSTOM_CSS = """')
        css_block = SRC[css_start:SRC.index('"""', css_start + 16)]
        self.assertIn("justify-content:center!important", css_block)
        self.assertIn("max-width:240px!important", css_block)
        self.assertIn("@media (min-width:900px)", css_block)


if __name__ == "__main__":
    unittest.main()
