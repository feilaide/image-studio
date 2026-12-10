"""v67 元素编辑：只改说明/图片、created_at 保留、坏图/db 失败、真实库快照。"""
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


class TestElemEditV67(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self._old = (el.ELEM_DIR, el.DB_PATH)
        el.ELEM_DIR, el.DB_PATH = d, d / ".db.json"
        self.warns = []
        self._old_warn = app.gr.Warning
        app.gr.Warning = lambda msg: self.warns.append(str(msg))
        self.png = el.ELEM_DIR / "甲元素.png"
        Image.new("RGB", (40, 30), "blue").save(self.png, "PNG")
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

    def _rec(self):
        db = el._load_db()
        self.assertEqual(len(db), 1)
        return db[0]

    def test_description_only_keeps_ref_and_created_at(self):
        before = self.png.read_bytes()
        status, ok = app._update_element("甲元素", "新说明", None)
        self.assertTrue(ok)
        self.assertEqual(status, "✅ 已更新元素：甲元素")
        rec = self._rec()
        self.assertEqual(rec["description"], "新说明")
        self.assertEqual(rec["reference_filename"], "甲元素.png")
        self.assertEqual(rec["created_at"], "2020-01-01T00:00:00")
        self.assertNotEqual(rec["updated_at"], "2020-01-01T00:00:00")
        self.assertEqual(self.png.read_bytes(), before)

    def test_image_only_keeps_description_and_created_at(self):
        before = self.png.read_bytes()
        status, ok = app._update_element(
            "甲元素", "原说明", Image.new("RGB", (40, 30), "red"))
        self.assertTrue(ok)
        rec = self._rec()
        self.assertEqual(rec["description"], "原说明")
        self.assertEqual(rec["reference_filename"], "甲元素.png")
        self.assertEqual(rec["created_at"], "2020-01-01T00:00:00")
        self.assertNotEqual(self.png.read_bytes(), before)

    def test_description_and_image_together(self):
        status, ok = app._update_element(
            "甲元素", "两者都改", Image.new("RGB", (48, 36), "lime"))
        self.assertTrue(ok)
        rec = self._rec()
        self.assertEqual(rec["description"], "两者都改")
        with Image.open(self.png) as im:
            self.assertEqual(im.size, (48, 36))

    def test_empty_description_allowed(self):
        status, ok = app._update_element("甲元素", "   ", None)
        self.assertTrue(ok)
        rec = self._rec()
        self.assertEqual(rec["description"], "")
        self.assertEqual(rec["reference_filename"], "甲元素.png")

    def test_bad_image_rejected_without_changes(self):
        before = self.png.read_bytes()
        status, ok = app._update_element("甲元素", "坏图说明", "Z:/definitely/missing.png")
        self.assertFalse(ok)
        self.assertIn("图片无法读取", status)
        rec = self._rec()
        self.assertEqual(rec["description"], "原说明")
        self.assertEqual(self.png.read_bytes(), before)

    def test_db_write_failure(self):
        old = el._save_db
        el._save_db = lambda elems: (_ for _ in ()).throw(OSError("磁盘只读"))
        try:
            status, ok = app._update_element("甲元素", "写不进去", None)
        finally:
            el._save_db = old
        self.assertFalse(ok)
        self.assertIn("保存失败", status)

    def test_same_name_never_adds_second_record(self):
        app._update_element("甲元素", "第一次", None)
        app._update_element("甲元素", "第二次", None)
        rec = self._rec()
        self.assertEqual(rec["name"], "甲元素")
        self.assertEqual(rec["description"], "第二次")

    def test_missing_element_rejected(self):
        status, ok = app._update_element("不存在", "x", None)
        self.assertFalse(ok)
        self.assertIn("元素不存在", status)
        self.assertEqual(len(el._load_db()), 1)

    def test_edit_prefill_returns_current_values(self):
        status, ok, name, desc = app._elem_edit_prefill(
            0, [{"kind": "element", "name": "甲元素"}])
        self.assertTrue(ok)
        self.assertEqual(name, "甲元素")
        self.assertEqual(desc, "原说明")
        self.assertIn("正在编辑元素", status)

    def test_edit_refuses_no_selection(self):
        status, ok, name, desc = app._elem_edit_prefill(None, [])
        self.assertFalse(ok)
        self.assertIn("请先点击一张卡片", status)
        self.assertEqual((name, desc), ("", ""))

    def test_edit_refuses_character(self):
        status, ok, name, desc = app._elem_edit_prefill(
            0, [{"kind": "character", "name": "测试角色"}])
        self.assertFalse(ok)
        self.assertIn("只能编辑元素", status)
        self.assertEqual((name, desc), ("", ""))

    def test_real_elements_snapshot_unchanged(self):
        app._update_element("不存在", "x", None)
        self.assertEqual(_snapshot(), REAL_SNAPSHOT)

    def test_ui_wiring(self):
        self.assertIn('gr.Button("✏️ 编辑元素", variant="secondary", scale=0)', SRC)
        self.assertIn('elem_edit_name = gr.Textbox(label="名字", interactive=False)', SRC)
        self.assertIn('label="换图（不选则保留原图）", type="pil",', SRC)
        self.assertIn('gr.Button("保存修改", variant="primary")', SRC)
        self.assertIn('gr.Button("取消", variant="secondary")', SRC)
        self.assertIn("elem_edit_panel", SRC)
        self.assertIn("elem_detail_body", SRC)
        self.assertIn("elem_edit_btn.click(", SRC)
        self.assertIn("elem_edit_save.click(", SRC)
        self.assertIn("elem_edit_cancel.click(", SRC)
        # O1：编辑/删除按钮在标题行；确认条在详情大图之前
        self.assertLess(SRC.index("elem_edit_btn = gr.Button"),
                        SRC.index("elem_delete_btn = gr.Button"))
        self.assertLess(SRC.index("elem_delete_confirm_row"),
                        SRC.index("elem_detail_body"))


if __name__ == "__main__":
    unittest.main()
