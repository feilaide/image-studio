"""v69 详情来源徽标 + 元素快速定位。定位为纯函数测试，不写真实 elements/。"""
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


def _meta(*names, kind="element"):
    return [{"kind": kind, "name": n, "description": "", "source": ""} for n in names]


class TestElemLocateV69(unittest.TestCase):
    def test_exact_name(self):
        status, ok, idx = app._locate_element("两面宿傩", _meta("两面宿傩", "乌萨奇"))
        self.assertTrue(ok)
        self.assertEqual(idx, 0)
        self.assertEqual(status, "🔍 已定位：两面宿傩")

    def test_unique_substring(self):
        status, ok, idx = app._locate_element("宿傩", _meta("两面宿傩", "乌萨奇"))
        self.assertTrue(ok)
        self.assertEqual(idx, 0)
        self.assertIn("已定位", status)

    def test_case_insensitive_substring(self):
        status, ok, idx = app._locate_element("blg", _meta("BLG_吉祥物", "乌萨奇"))
        self.assertTrue(ok)
        self.assertEqual(idx, 0)

    def test_exact_beats_substring(self):
        status, ok, idx = app._locate_element("宿傩", _meta("两面宿傩", "宿傩"))
        self.assertTrue(ok)
        self.assertEqual(idx, 1)

    def test_multiple_matches(self):
        status, ok, idx = app._locate_element(
            "元素", _meta("元素A", "元素B", "元素C", "元素D"))
        self.assertFalse(ok)
        self.assertIsNone(idx)
        self.assertIn("找到 4 个匹配", status)
        self.assertIn("元素A、元素B、元素C", status)
        self.assertTrue(status.endswith("…"))

    def test_three_matches_no_ellipsis(self):
        status, ok, idx = app._locate_element("元素", _meta("元素A", "元素B", "元素C"))
        self.assertFalse(ok)
        self.assertIn("找到 3 个匹配", status)
        self.assertFalse(status.endswith("…"))

    def test_not_found(self):
        status, ok, idx = app._locate_element("不存在", _meta("两面宿傩"))
        self.assertFalse(ok)
        self.assertIsNone(idx)
        self.assertEqual(status, "⚠️ 未找到元素：不存在")

    def test_empty_query(self):
        for q in ("", "   "):
            status, ok, idx = app._locate_element(q, _meta("两面宿傩"))
            self.assertFalse(ok)
            self.assertIsNone(idx)
            self.assertEqual(status, "⚠️ 请输入元素名")

    def test_character_locate_and_edit_guard(self):
        meta = _meta("测试角色", kind="character")
        status, ok, idx = app._locate_element("测试", meta)
        self.assertTrue(ok)
        self.assertEqual(idx, 0)
        pstatus, pok, name, desc = app._elem_edit_prefill(0, meta)
        self.assertFalse(pok)
        self.assertIn("只能编辑元素", pstatus)
        # 删除同样只允许 element
        self.assertIn('meta[idx]["kind"] != "element"', SRC)

    def test_source_badge_in_head_before_body(self):
        self.assertIn('elem_classes=["lib_head", "elem_detail_head"]', SRC)
        self.assertLess(SRC.index('elem_detail_source = gr.Markdown("来源：未记录"'),
                        SRC.index("as elem_detail_body:"))
        self.assertIn("elem_detail_head .sec_note", SRC)
        self.assertIn("max-width:340px!important", SRC)
        self.assertIn("font-size:12px!important", SRC)

    def test_jump_ui_wiring(self):
        self.assertIn('placeholder="输入元素名，回车定位（支持唯一包含匹配）"', SRC)
        self.assertIn('gr.Button("🔍 定位", variant="secondary", scale=0)', SRC)
        self.assertIn("elem_jump_btn.click(", SRC)
        self.assertIn("elem_jump_box.submit(", SRC)
        self.assertIn("_reset_after_jump", SRC)

    def test_real_elements_snapshot_unchanged(self):
        app._locate_element("不存在", _meta("两面宿傩"))
        self.assertEqual(_snapshot(), REAL_SNAPSHOT)


if __name__ == "__main__":
    unittest.main()
