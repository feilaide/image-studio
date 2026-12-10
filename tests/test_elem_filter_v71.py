"""v71 元素来源筛选（全部/有来源/未记录）。tempfile，不写真实 elements/。"""
import hashlib
import tempfile
import unittest
from pathlib import Path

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


class TestElemFilterV71(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self._old = (el.ELEM_DIR, el.DB_PATH)
        el.ELEM_DIR, el.DB_PATH = d, d / ".db.json"

        self.char_dir = d / "characters"
        self.char_dir.mkdir()
        (self.char_dir / "角色A.png").write_bytes(b"x")
        self._old_char = app.meme.CHAR_DIR
        app.meme.CHAR_DIR = self.char_dir

        self._old_mode = app._ELEM_SORT_MODE
        self._old_filter = app._ELEM_SOURCE_FILTER
        el._save_db([
            {"name": "A元素", "description": "", "source": "梗指南", "reference_filename": "",
             "created_at": "2020-01-01T00:00:00", "updated_at": "2024-01-01T00:00:00"},
            {"name": "B元素", "description": "", "source": "", "reference_filename": ""},
            {"name": "C元素", "description": "", "reference_filename": "",
             "created_at": "2022-01-01T00:00:00"},
            {"name": "D元素", "description": "", "source": "   ", "reference_filename": ""},
            {"name": "E元素", "description": "", "source": "热榜", "reference_filename": "",
             "created_at": "2021-01-01T00:00:00", "updated_at": "2023-01-01T00:00:00"},
        ])

    def tearDown(self):
        app._ELEM_SORT_MODE = self._old_mode
        app._ELEM_SOURCE_FILTER = self._old_filter
        app.meme.CHAR_DIR = self._old_char
        el.ELEM_DIR, el.DB_PATH = self._old
        self.tmp.cleanup()

    def _items(self, flt, mode="name"):
        app._ELEM_SOURCE_FILTER = flt
        app._ELEM_SORT_MODE = mode
        return app._build_elem_browser_items()

    def _names(self, flt, mode="name"):
        _, meta = self._items(flt, mode)
        return [m["name"] for m in meta]

    def test_all_includes_chars(self):
        self.assertEqual(self._names("all"),
                         ["A元素", "B元素", "C元素", "D元素", "E元素", "角色A"])

    def test_with_source_only(self):
        self.assertEqual(self._names("with_source"), ["A元素", "E元素"])
        _, meta = self._items("with_source")
        self.assertTrue(all(m["kind"] == "element" for m in meta))

    def test_no_source_includes_missing_and_blank(self):
        self.assertEqual(self._names("no_source"), ["B元素", "C元素", "D元素"])
        _, meta = self._items("no_source")
        self.assertTrue(all(m["kind"] == "element" for m in meta))

    def test_blank_and_missing_count_as_no_source(self):
        names = self._names("no_source")
        self.assertIn("B元素", names)
        self.assertIn("C元素", names)
        self.assertIn("D元素", names)
        self.assertNotIn("A元素", names)

    def test_recent_within_with_source(self):
        self.assertEqual(self._names("with_source", "recent"), ["A元素", "E元素"])

    def test_recent_within_no_source(self):
        # C 有 created_at(2022)，B/D 无时间按名字
        self.assertEqual(self._names("no_source", "recent"), ["C元素", "B元素", "D元素"])

    def test_chars_hidden_in_both_filters(self):
        for flt in ("with_source", "no_source"):
            _, meta = self._items(flt)
            self.assertNotIn("角色A", [m["name"] for m in meta])

    def test_locate_uses_filtered_meta(self):
        _, meta = self._items("with_source")
        status, ok, idx = app._locate_element("A元素", meta)
        self.assertTrue(ok)
        self.assertEqual(idx, 0)
        status, ok, idx = app._locate_element("B元素", meta)
        self.assertFalse(ok)
        self.assertIn("未找到", status)

    def test_import_and_edit_reset_filter(self):
        self.assertIn('_ELEM_SOURCE_FILTER = "all"', SRC)
        # 导入 / 编辑成功分支都把下拉回到「全部」
        self.assertIn('gr.update(value="全部"))', SRC)
        self.assertIn("elem_import_source, elem_filter]", SRC)
        self.assertIn("elem_detail_source, elem_browser_gallery,\n                 elem_filter]", SRC)

    def test_filter_uses_input_not_change(self):
        self.assertIn("elem_filter.input(", SRC)
        self.assertNotIn("elem_filter.change(", SRC)

    def test_import_edit_still_output_filter(self):
        self.assertIn("elem_import_source, elem_filter]", SRC)
        self.assertIn("elem_detail_source, elem_browser_gallery,\n                 elem_filter]", SRC)

    def test_filter_ui_wiring(self):
        self.assertIn('choices=["全部", "有来源", "未记录"], value="全部"', SRC)
        self.assertIn("min_width=140", SRC)
        self.assertIn("elem_filter.input(", SRC)
        self.assertIn("_on_elem_filter", SRC)
        self.assertIn('f"🔎 筛选：{label} · {len(items)} 张"', SRC)
        self.assertIn('_ELEM_SOURCE_FILTER = "all"', SRC)

    def test_real_elements_snapshot_unchanged(self):
        self._items("no_source", "recent")
        self.assertEqual(_snapshot(), REAL_SNAPSHOT)


if __name__ == "__main__":
    unittest.main()
