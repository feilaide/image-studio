"""v70 来源徽标自适应 + 元素排序（名字 / 最近更新）。tempfile，不写真实 elements/。"""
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


class TestElemSortV70(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self._old = (el.ELEM_DIR, el.DB_PATH)
        el.ELEM_DIR, el.DB_PATH = d, d / ".db.json"

        self.char_dir = d / "characters"
        self.char_dir.mkdir()
        for n in ("角色B.png", "角色A.png"):
            (self.char_dir / n).write_bytes(b"x")
        self._old_char = app.meme.CHAR_DIR
        app.meme.CHAR_DIR = self.char_dir

        self._old_mode = app._ELEM_SORT_MODE
        el._save_db([
            {"name": "A元素", "description": "", "reference_filename": "",
             "created_at": "2020-01-01T00:00:00", "updated_at": "2020-01-01T00:00:00"},
            {"name": "B元素", "description": "", "reference_filename": "",
             "created_at": "2024-01-01T00:00:00", "updated_at": "2024-06-01T00:00:00"},
            {"name": "C元素", "description": "", "reference_filename": "",
             "created_at": "2022-01-01T00:00:00"},
            {"name": "D元素", "description": "", "reference_filename": ""},
            {"name": "E元素", "description": "", "reference_filename": ""},
        ])

    def tearDown(self):
        app._ELEM_SORT_MODE = self._old_mode
        app.meme.CHAR_DIR = self._old_char
        el.ELEM_DIR, el.DB_PATH = self._old
        self.tmp.cleanup()

    def _items(self, mode):
        app._ELEM_SORT_MODE = mode
        return app._build_elem_browser_items()

    def test_default_name_order(self):
        app._ELEM_SORT_MODE = "name"
        _, meta = self._items("name")
        self.assertEqual([m["name"] for m in meta],
                         ["A元素", "B元素", "C元素", "D元素", "E元素", "角色A", "角色B"])

    def test_recent_order(self):
        _, meta = self._items("recent")
        self.assertEqual([m["name"] for m in meta],
                         ["B元素", "C元素", "A元素", "D元素", "E元素", "角色A", "角色B"])

    def test_updated_missing_falls_back_to_created(self):
        _, meta = self._items("recent")
        names = [m["name"] for m in meta]
        self.assertLess(names.index("C元素"), names.index("A元素"))

    def test_both_missing_keeps_name_order(self):
        _, meta = self._items("recent")
        names = [m["name"] for m in meta]
        self.assertLess(names.index("D元素"), names.index("E元素"))

    def test_characters_always_after_elements(self):
        for mode in ("name", "recent"):
            _, meta = self._items(mode)
            kinds = [m["kind"] for m in meta]
            self.assertEqual(kinds, ["element"] * 5 + ["character"] * 2)
            self.assertEqual([m["name"] for m in meta[-2:]], ["角色A", "角色B"])

    def test_captions_match_meta_order(self):
        items, meta = self._items("recent")
        self.assertEqual(len(items), len(meta))
        for (_, caption), m in zip(items, meta):
            self.assertTrue(caption.endswith(m["name"]))
            self.assertIn("[元素]" if m["kind"] == "element" else "[角色]", caption)

    def test_recent_locate_first_element(self):
        _, meta = self._items("recent")
        first = meta[0]["name"]
        self.assertEqual(first, "B元素")
        status, ok, idx = app._locate_element(first, meta)
        self.assertTrue(ok)
        self.assertEqual(idx, 0)
        pstatus, pok, name, desc = app._elem_edit_prefill(0, meta)
        self.assertTrue(pok)
        self.assertEqual(name, first)
        self.assertIn("已定位", status)

    def test_edit_moves_element_to_front_in_recent(self):
        self._items("recent")
        el.save_element("A元素", "刚改过")
        _, meta = self._items("recent")
        self.assertEqual(meta[0]["name"], "A元素")

    def test_badge_css_is_content_sized(self):
        self.assertIn("flex:0 1 auto!important;width:auto!important;max-width:340px!important", SRC)
        self.assertIn("font-size:12px!important", SRC)

    def test_title_grows_and_buttons_anchor_right(self):
        self.assertIn(
            "#elem_browser_view .elem_detail_head .sec_title{\n"
            "  flex:1 1 auto!important;flex-basis:0!important;min-width:0!important;",
            SRC,
        )
        self.assertIn(
            "#elem_browser_view .elem_detail_head button{flex:0 0 auto!important;}",
            SRC,
        )

    def test_sort_ui_wiring(self):
        self.assertIn('choices=["名字", "最近更新"], value="名字"', SRC)
        self.assertIn("elem_sort.change(", SRC)
        self.assertIn("_on_elem_sort", SRC)
        self.assertIn('f"↕️ 排序：{mode_label}"', SRC)
        self.assertIn("_ELEM_SORT_MODE = \"name\"", SRC)

    def test_real_elements_snapshot_unchanged(self):
        self._items("recent")
        self.assertEqual(_snapshot(), REAL_SNAPSHOT)


if __name__ == "__main__":
    unittest.main()
