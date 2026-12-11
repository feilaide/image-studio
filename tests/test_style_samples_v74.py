"""v74 风格渲染示例素材：只填入上传框，不生成。"""
import unittest
from pathlib import Path
from types import SimpleNamespace

import app

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestStyleSamplesV74(unittest.TestCase):
    def test_samples_exist_and_large_enough(self):
        self.assertEqual(len(app.STYLE_SAMPLES), 3)
        self.assertEqual([x[0] for x in app.STYLE_SAMPLES], ["人像", "柯基", "湖景"])
        for label, path in app.STYLE_SAMPLES:
            self.assertTrue(path.is_file(), f"{label} 缺失：{path}")
            self.assertGreater(path.stat().st_size, 20 * 1024, f"{label} 小于 20KB")
        self.assertEqual(len(app.STYLE_SAMPLE_FILES), 3)

    def test_gallery_and_select_wired(self):
        self.assertIn("style_sample_gallery = gr.Gallery(", SRC)
        for name in ("style_sample_portrait.jpg", "style_sample_corgi.jpg",
                     "style_sample_lake.jpg"):
            self.assertIn(name, SRC)
        self.assertIn("style_sample_gallery.select(", SRC)

    def test_select_outputs_only_input_and_status(self):
        start = SRC.index("style_sample_gallery.select(")
        block = SRC[start:SRC.index(")", SRC.index("outputs=[", start)) + 1]
        self.assertIn("outputs=[style_in_img, style_status]", block)
        self.assertNotIn("style_dropdown", block)
        self.assertNotIn("style_mode", block)
        self.assertNotIn("style_extra", block)
        self.assertNotIn("style_use_refs", block)

    def test_info_and_pick_are_fill_only(self):
        for i, label in enumerate(["人像", "柯基", "湖景"]):
            got_label, got_path = app._style_sample_info(i)
            self.assertEqual(got_label, label)
            self.assertEqual(got_path, str(app.STYLE_SAMPLES[i][1]))
        for bad in (-1, 3, "0", None):
            self.assertEqual(app._style_sample_info(bad), (None, None))

        path, status = app._pick_style_sample(SimpleNamespace(index=0))
        self.assertEqual(path, str(app.STYLE_SAMPLES[0][1]))
        self.assertIn("已放入「人像」示例图", status)
        self.assertIn("选个风格", status)
        self.assertIn("开始生成", status)

        bad_path, bad_status = app._pick_style_sample(SimpleNamespace(index=9))
        self.assertIsInstance(bad_path, dict)
        self.assertIn("示例图暂不可用", bad_status)

        body = SRC[SRC.index("def _pick_style_sample("):
                   SRC.index("def ", SRC.index("def _pick_style_sample(") + 5)]
        for call in ("generate(", "save(", "upload("):
            self.assertNotIn(call, body)

    def test_gallery_readonly_and_controls_hidden(self):
        gallery_block = SRC[SRC.index("style_sample_gallery = gr.Gallery("):
                            SRC.index("style_dropdown = gr.Dropdown(")]
        self.assertIn("interactive=False", gallery_block)
        self.assertNotIn("interactive=True", gallery_block)

        upload_block = SRC[SRC.index("style_in_img.upload("):
                          SRC.index("style_in_img.clear(")]
        self.assertIn("outputs=[style_status]", upload_block)
        self.assertNotIn("style_out_img", upload_block)

        css_start = SRC.index('CUSTOM_CSS = """')
        css_block = SRC[css_start:SRC.index('"""', css_start + 16)]
        for selector in (".delete-button", ".upload-container", ".icon-button-wrapper"):
            self.assertIn(selector, css_block)
        self.assertIn("display:none!important", css_block)

    def test_manual_upload_and_clear_update_status(self):
        self.assertIn("style_in_img.clear(lambda: \"\", outputs=[style_status])", SRC)


if __name__ == "__main__":
    unittest.main()
