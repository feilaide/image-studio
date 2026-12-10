"""v68 元素来源字段 + 编辑/删除/导入三态互斥。全部 tempfile，不碰真实 elements/。"""
import hashlib
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import app
import modules.elements as el

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")
REAL_DIR = ROOT / "elements"


def _snapshot():
    files = [p for p in REAL_DIR.iterdir() if p.is_file()]
    db = REAL_DIR / ".db.json"
    digest = hashlib.md5(db.read_bytes()).hexdigest() if db.exists() else ""
    return len(files), digest


REAL_SNAPSHOT = _snapshot()


class TestElemSourceV68(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self._old = (el.ELEM_DIR, el.DB_PATH)
        el.ELEM_DIR, el.DB_PATH = d, d / ".db.json"
        self.warns = []
        self._old_warn = app.gr.Warning
        app.gr.Warning = lambda msg: self.warns.append(str(msg))
        self.img = Image.new("RGB", (32, 32), "blue")
        self.png = el.ELEM_DIR / "甲元素.png"
        self.img.save(self.png, "PNG")
        # 老记录：没有 source 字段
        el._save_db([{
            "name": "甲元素", "description": "原说明",
            "reference_filename": "甲元素.png",
            "created_at": "2020-01-01T00:00:00",
            "updated_at": "2020-01-01T00:00:00",
        }])

    def tearDown(self):
        el.ELEM_DIR, el.DB_PATH = self._old
        app.gr.Warning = self._old_warn
        self.tmp.cleanup()

    def _rec(self, name="甲元素"):
        return next(e for e in el._load_db() if e["name"] == name)

    def _meta(self):
        return app._build_elem_browser_items()[1]

    def test_import_with_source(self):
        status, ok = app._import_element(self.img, "新元素", "新说明", "小红书")
        self.assertTrue(ok)
        self.assertIn("已导入元素", status)
        rec = self._rec("新元素")
        self.assertEqual(rec["source"], "小红书")
        self.assertEqual(rec["description"], "新说明")
        self.assertTrue((el.ELEM_DIR / rec["reference_filename"]).exists())

    def test_import_without_source(self):
        status, ok = app._import_element(self.img, "无来源", "说明")
        self.assertTrue(ok)
        self.assertEqual(self._rec("无来源")["source"], "")

    def test_save_without_source_preserves_old(self):
        el.save_element("甲元素", "原说明", source="梗指南")
        el.save_element("甲元素", "改说明")
        rec = self._rec()
        self.assertEqual(rec["source"], "梗指南")
        self.assertEqual(rec["description"], "改说明")

    def test_save_empty_string_clears_source(self):
        el.save_element("甲元素", "原说明", source="梗指南")
        el.save_element("甲元素", "原说明", source="   ")
        self.assertEqual(self._rec()["source"], "")

    def test_edit_only_source_keeps_other_fields(self):
        el.save_element("甲元素", "原说明", source="梗指南")
        before = self._rec()
        status, ok = app._update_element("甲元素", "原说明", None, "热榜")
        self.assertTrue(ok)
        rec = self._rec()
        self.assertEqual(rec["source"], "热榜")
        self.assertEqual(rec["description"], before["description"])
        self.assertEqual(rec["reference_filename"], before["reference_filename"])
        self.assertEqual(rec["created_at"], before["created_at"])

    def test_edit_clear_source_shows_unrecorded(self):
        el.save_element("甲元素", "原说明", source="热榜")
        app._update_element("甲元素", "原说明", None, "")
        self.assertEqual(app._format_element_source(self._rec().get("source", "")),
                         "来源：未记录")

    def test_old_record_without_source_is_compatible(self):
        elem, img = el.load_element("甲元素")
        self.assertNotIn("source", elem)
        self.assertEqual(img.size, (32, 32))
        meta = self._meta()
        self.assertEqual(meta[0]["source"], "")
        self.assertEqual(app._format_element_source(meta[0]["source"]), "来源：未记录")

    def test_edit_prefill_full_includes_source(self):
        el.save_element("甲元素", "原说明", source="梗指南")
        status, ok, name, desc, source = app._elem_edit_prefill_full(0, self._meta())
        self.assertTrue(ok)
        self.assertEqual(name, "甲元素")
        self.assertEqual(desc, "原说明")
        self.assertEqual(source, "梗指南")

    def test_edit_prefill_keeps_legacy_four_tuple(self):
        self.assertEqual(len(app._elem_edit_prefill(0, self._meta())), 4)

    def test_edit_then_resets_delete_state(self):
        self.assertIn(
            "outputs=[elem_delete_confirm_row, elem_delete_btn,\n"
            "                 elem_delete_pending, elem_delete_timer, elem_delete_confirm_text]",
            SRC,
        )
        self.assertIn("elem_edit_btn.click(", SRC)
        self.assertIn(").then(", SRC)

    def test_delete_then_closes_edit_panel(self):
        self.assertIn(
            "outputs=[elem_edit_panel, elem_detail_body, elem_edit_name,\n"
            "                 elem_edit_desc, elem_edit_source, elem_edit_img]",
            SRC,
        )

    def test_import_then_resets_confirm_and_edit(self):
        self.assertIn(
            "outputs=[elem_delete_confirm_row, elem_delete_btn, elem_delete_pending,\n"
            "                 elem_delete_timer, elem_delete_confirm_text,\n"
            "                 elem_edit_panel, elem_detail_body, elem_edit_name,\n"
            "                 elem_edit_desc, elem_edit_source, elem_edit_img]",
            SRC,
        )

    def test_ui_wiring(self):
        self.assertIn('elem_import_source = gr.Textbox(', SRC)
        self.assertIn('label="来源（可选）",\n                                placeholder="梗指南 / 小红书 / 朋友发的 / 热榜…"', SRC)
        self.assertIn('elem_edit_source = gr.Textbox(label="来源（可选）")', SRC)
        self.assertIn('elem_detail_source = gr.Markdown("来源：未记录", elem_classes=["sec_note"])', SRC)
        self.assertIn("_on_elem_select_source", SRC)

    def test_real_elements_snapshot_unchanged(self):
        app._import_element(self.img, "仅临时", "x", "y")
        self.assertEqual(_snapshot(), REAL_SNAPSHOT)


if __name__ == "__main__":
    unittest.main()
