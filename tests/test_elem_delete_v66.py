"""v66 元素删除 + 详情页导入收口。全部 tempfile，不写/删真实 elements/。"""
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
    files = [p for p in REAL_DIR.rglob("*") if p.is_file()]
    return len(files), sum(p.stat().st_size for p in files)


REAL_SNAPSHOT = _snapshot()


class TestElemDeleteV66(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self._old = (el.ELEM_DIR, el.DB_PATH)
        el.ELEM_DIR, el.DB_PATH = d, d / ".db.json"
        self.warns = []
        self._old_warn = app.gr.Warning
        app.gr.Warning = lambda msg: self.warns.append(str(msg))
        for name in ("甲元素", "乙元素"):
            el.save_element(name, f"{name}说明", Image.new("RGB", (32, 32), "blue"))

    def tearDown(self):
        el.ELEM_DIR, el.DB_PATH = self._old
        app.gr.Warning = self._old_warn
        self.tmp.cleanup()

    def test_delete_success_removes_png_and_db(self):
        rec = next(e for e in el.list_elements() if e["name"] == "甲元素")
        png = el.ELEM_DIR / rec["reference_filename"]
        self.assertTrue(png.exists())
        status, ok = app._delete_element_safe("甲元素")
        self.assertTrue(ok)
        self.assertEqual(status, "🗑 已删除元素：甲元素")
        self.assertFalse(png.exists())
        self.assertEqual([e["name"] for e in el.list_elements()], ["乙元素"])

    def test_delete_missing_element(self):
        status, ok = app._delete_element_safe("不存在")
        self.assertFalse(ok)
        self.assertIn("删除失败", status)
        self.assertIn("元素不存在", status)
        self.assertEqual(len(el.list_elements()), 2)

    def test_delete_empty_name(self):
        status, ok = app._delete_element_safe("")
        self.assertFalse(ok)
        self.assertIn("元素不存在", status)
        self.assertEqual(len(el.list_elements()), 2)

    def test_delete_last_element_leaves_empty_library(self):
        self.assertTrue(app._delete_element_safe("甲元素")[1])
        status, ok = app._delete_element_safe("乙元素")
        self.assertTrue(ok)
        self.assertEqual(el.list_elements(), [])

    def test_delete_twice_is_safe(self):
        self.assertTrue(app._delete_element_safe("甲元素")[1])
        status, ok = app._delete_element_safe("甲元素")
        self.assertFalse(ok)
        self.assertIn("元素不存在", status)
        self.assertEqual([e["name"] for e in el.list_elements()], ["乙元素"])

    def test_delete_db_write_failure_no_crash(self):
        old = el._save_db
        el._save_db = lambda elems: (_ for _ in ()).throw(OSError("磁盘只读"))
        try:
            status, ok = app._delete_element_safe("甲元素")
        finally:
            el._save_db = old
        self.assertFalse(ok)
        self.assertIn("删除失败", status)

    def test_real_elements_snapshot_unchanged(self):
        app._delete_element_safe("不存在的元素")
        self.assertEqual(_snapshot(), REAL_SNAPSHOT)

    def test_ui_import_from_detail_wiring(self):
        self.assertIn("def _open_elem_import():", SRC)
        self.assertIn(
            "outputs=[elem_import_panel, elem_grid_wrap, elem_detail_wrap,\n"
            "                 elem_browser_index, elem_browser_gallery, elem_grid_empty]",
            SRC,
        )
        self.assertIn("items, _ = _build_elem_browser_items()", SRC)

    def test_ui_delete_wiring(self):
        self.assertIn('gr.Button("🗑 删除元素", variant="stop", scale=0)', SRC)
        self.assertIn('gr.Button("确认删除", variant="stop", scale=0)', SRC)
        self.assertIn("elem_delete_timer = gr.Timer(4, active=False)", SRC)
        self.assertIn('gr.update(value="再次点击确认删除")', SRC)
        self.assertIn('f"确认删除「{m[\'name\']}」？"', SRC)
        self.assertIn("elem_delete_confirm_btn.click(", SRC)
        self.assertIn("elem_delete_timer.tick(", SRC)


if __name__ == "__main__":
    unittest.main()
