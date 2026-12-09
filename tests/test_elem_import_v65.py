"""v65 元素导入：校验顺序 / 同名拦截 / 文件名安全 / 缩放 / db 失败。全部 tempfile。"""
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import app
import modules.elements as el

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestElemImportV65(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self._old = (el.ELEM_DIR, el.DB_PATH)
        el.ELEM_DIR, el.DB_PATH = d, d / ".db.json"
        self.warns = []
        self._old_warn = app.gr.Warning
        app.gr.Warning = lambda msg: self.warns.append(str(msg))
        el._save_db([{"name": "已有元素", "description": "x",
                      "reference_filename": "", "created_at": "t", "updated_at": "t"}])

    def tearDown(self):
        el.ELEM_DIR, el.DB_PATH = self._old
        app.gr.Warning = self._old_warn
        self.tmp.cleanup()

    def _img(self, size=(64, 48)):
        return Image.new("RGB", size, "red")

    def test_empty_name(self):
        status, ok = app._import_element(self._img(), "   ", "d")
        self.assertFalse(ok)
        self.assertIn("名字不能为空", status)
        self.assertEqual(len(el._load_db()), 1)

    def test_duplicate_name(self):
        status, ok = app._import_element(self._img(), "已有元素", "新说明")
        self.assertFalse(ok)
        self.assertIn("已存在", status)
        self.assertEqual(len(el._load_db()), 1)
        self.assertEqual(el._load_db()[0]["description"], "x")

    def test_no_image(self):
        status, ok = app._import_element(None, "新元素", "")
        self.assertFalse(ok)
        self.assertIn("请先上传元素图", status)
        self.assertEqual(len(el._load_db()), 1)

    def test_bad_image(self):
        status, ok = app._import_element("Z:/definitely/missing.png", "新元素", "")
        self.assertFalse(ok)
        self.assertIn("图片无法读取", status)
        self.assertEqual(len(el._load_db()), 1)

    def test_success_and_refresh_fields(self):
        status, ok = app._import_element(self._img(), "新元素", " 梗说明 ")
        self.assertTrue(ok)
        self.assertEqual(status, "✅ 已导入元素：新元素")
        db = el._load_db()
        self.assertEqual(len(db), 2)
        names = [e["name"] for e in db]
        self.assertIn("新元素", names)
        rec = next(e for e in db if e["name"] == "新元素")
        self.assertEqual(rec["description"], "梗说明")
        self.assertTrue((el.ELEM_DIR / rec["reference_filename"]).is_file())

    def test_slash_name_kept_in_db(self):
        status, ok = app._import_element(self._img(), "  a/b:c  ", "")
        self.assertTrue(ok)
        rec = next(e for e in el._load_db() if e["name"] == "a/b:c")
        self.assertEqual(rec["name"], "a/b:c")            # db 保留原名字（已去首尾空格）
        self.assertEqual(rec["reference_filename"], "a_b_c.png")

    def test_oversize_resized(self):
        status, ok = app._import_element(self._img((2400, 1200)), "超大图", "")
        self.assertTrue(ok)
        rec = next(e for e in el._load_db() if e["name"] == "超大图")
        with Image.open(el.ELEM_DIR / rec["reference_filename"]) as im:
            self.assertEqual(max(im.size), el.MAX_REFERENCE_SIZE)

    def test_db_write_failure(self):
        old = el._save_db
        el._save_db = lambda elems: (_ for _ in ()).throw(OSError("磁盘满"))
        try:
            status, ok = app._import_element(self._img(), "写入失败", "")
        finally:
            el._save_db = old
        self.assertFalse(ok)
        self.assertIn("保存失败", status)

    def test_second_save_duplicate(self):
        app._import_element(self._img(), "连点元素", "")
        status, ok = app._import_element(self._img(), "连点元素", "")
        self.assertFalse(ok)
        self.assertIn("已存在", status)
        self.assertEqual(len(el._load_db()), 2)  # 1 预置 + 1 新增

    def test_ui_wiring(self):
        self.assertIn('gr.Button("➕ 导入元素", variant="secondary", scale=0)', SRC)
        self.assertIn('gr.Image(\n                            label="元素图", type="pil", sources=["upload"], height=220, scale=1,', SRC)
        self.assertIn('elem_import_name = gr.Textbox(label="名字")', SRC)
        self.assertIn('elem_import_desc = gr.Textbox(label="梗说明", lines=3)', SRC)
        self.assertIn('gr.Button("保存元素", variant="primary")', SRC)
        self.assertIn('gr.Button("取消", variant="secondary")', SRC)
        self.assertIn('elem_import_cancel.click(\n        lambda: gr.update(visible=False)', SRC)
        self.assertIn('elem_classes=["style_ref_files"]', SRC)
        self.assertIn('#style_browser_view .style_ref_files{height:126px!important', SRC)


if __name__ == "__main__":
    unittest.main()
