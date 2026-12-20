"""v63 参考图开关 / 元素梗说明 / 风格卡片角标：零真实 API。"""
import unittest
from pathlib import Path

from PIL import Image

import app
import modules.style_lab as sl

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestRefsToggleV63(unittest.TestCase):
    def test_use_refs_false_no_file_read(self):
        old_prompt = app.style_lab.get_style_prompt
        old_refs = app.style_lab.get_style_refs
        old_stylize = app.stylize.stylize
        app.style_lab.get_style_prompt = lambda name: "水彩"
        calls = {"refs": 0}

        def boom(*a, **kw):
            calls["refs"] += 1
            raise AssertionError("use_refs=False 时不应读取参考图")

        app.style_lab.get_style_refs = boom
        captured = {}

        def fake_stylize(img, prompt, extra="", mode=None, style_refs=None, full_prompt=""):
            captured["refs"] = style_refs
            captured["full_prompt"] = full_prompt
            return img

        app.stylize.stylize = fake_stylize
        try:
            # 99 号：stylize_image 去掉了 mode 参数
            _img, status = app.stylize_image(Image.new("RGB", (8, 8), "white"),
                                             "水彩", "", False)
        finally:
            app.style_lab.get_style_prompt = old_prompt
            app.style_lab.get_style_refs = old_refs
            app.stylize.stylize = old_stylize
        self.assertEqual(calls["refs"], 0)
        self.assertEqual(captured["refs"], [])
        self.assertEqual(captured["full_prompt"], "")
        self.assertIn("参考图已关闭", status)
        self.assertNotIn("轻量", status)
        self.assertNotIn("彻底", status)

    def test_use_refs_true_status_and_binding(self):
        self.assertIn('style_use_refs = gr.Checkbox(label="使用风格参考样图（更贴画风）", value=True)', SRC)
        self.assertIn("style_extra, style_use_refs]", SRC)
        self.assertNotIn("style_mode", SRC)
        self.assertNotIn("重绘档位", SRC)
        self.assertIn('f"✅ 已生成「{style_name}」风格（{ref_text}）"', SRC)

    def test_elem_meta_description(self):
        items, meta = app._build_elem_browser_items()
        self.assertEqual(len(items), len(meta))
        for m in meta:
            self.assertIn("description", m)
            self.assertIsInstance(m["description"], str)
            if m["kind"] == "character":
                self.assertEqual(m["description"], "")
        self.assertTrue(any(m["kind"] == "element" for m in meta))

    def test_elem_detail_desc_ui(self):
        self.assertIn('elem_detail_desc = gr.Markdown("暂无说明", elem_classes=["sec_note"])', SRC)
        self.assertIn('m.get("description") or "暂无说明"', SRC)
        self.assertIn("elem_detail_title, elem_detail_desc]", SRC)

    def test_style_caption_counts(self):
        items, names = app._build_style_browser_items()
        self.assertEqual(len(items), len(names))
        checked = 0
        for (media, caption), name in zip(items, names):
            n = len(sl.get_style_refs(name))
            base = caption.split(" · ")[0]
            if n:
                self.assertEqual(caption, f"{base} · {n}图")
                checked += 1
            else:
                self.assertNotIn("图", caption)
        self.assertGreater(checked, 0)
        # 与详情页「参考图 N 张」同源
        self.assertIn("参考图 {len(refs)} 张", SRC)

    def test_long_desc_css(self):
        self.assertIn("#elem_browser_view .sec_note{", SRC)
        self.assertIn("overflow-wrap:anywhere!important", SRC)


if __name__ == "__main__":
    unittest.main()
