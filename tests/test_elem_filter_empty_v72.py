"""v72 筛选结果计数 + 专属空态文案。纯文案/源码测试，不写真实 elements/。"""
import hashlib
import unittest
from pathlib import Path

import app

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")
REAL_DIR = ROOT / "elements"


def _snapshot():
    files = [p for p in REAL_DIR.iterdir() if p.is_file()]
    db = REAL_DIR / ".db.json"
    digest = hashlib.md5(db.read_bytes()).hexdigest() if db.exists() else ""
    return len(files), digest


REAL_SNAPSHOT = _snapshot()


class TestElemFilterEmptyV72(unittest.TestCase):
    def setUp(self):
        self._old = app._ELEM_SOURCE_FILTER

    def tearDown(self):
        app._ELEM_SOURCE_FILTER = self._old

    def test_all_empty_message(self):
        app._ELEM_SOURCE_FILTER = "all"
        msg = app._elem_empty_message()
        self.assertIn("还没有元素 / 角色", msg)
        self.assertIn("保存到元素库", msg)

    def test_with_source_empty_message(self):
        app._ELEM_SOURCE_FILTER = "with_source"
        msg = app._elem_empty_message()
        self.assertIn("有来源：当前没有元素", msg)
        self.assertIn("未记录", msg)

    def test_no_source_empty_message(self):
        app._ELEM_SOURCE_FILTER = "no_source"
        msg = app._elem_empty_message()
        self.assertIn("未记录：没有待补元素", msg)
        self.assertIn("所有元素都已记录来源", msg)

    def test_filter_status_has_count(self):
        self.assertIn('f"🔎 筛选：{label} · {len(items)} 张"', SRC)
        handler = SRC[SRC.index("def _on_elem_filter"):SRC.index("elem_filter.input(")]
        self.assertIn("gr.update(value=_elem_empty_message(), visible=not has)", handler)

    def test_delete_and_import_update_empty_text(self):
        delete = SRC[SRC.index("def _elem_delete_commit"):SRC.index("def _elem_delete_click")]
        self.assertIn("gr.update(value=_elem_empty_message(), visible=not has)", delete)
        imp = SRC[SRC.index("def _save_elem_import"):SRC.index("elem_import_save.click")]
        self.assertIn("gr.update(value=_elem_empty_message(), visible=not has)", imp)

    def test_empty_helper_does_not_touch_db(self):
        for flt in ("all", "with_source", "no_source"):
            app._ELEM_SOURCE_FILTER = flt
            self.assertIsInstance(app._elem_empty_message(), str)
        self.assertEqual(_snapshot(), REAL_SNAPSHOT)


if __name__ == "__main__":
    unittest.main()
