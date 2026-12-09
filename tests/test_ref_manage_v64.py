"""v64 参考图管理：添加 / 删除 / 设封面 / 路径白名单 / 上限。全部在临时目录内。"""
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import app
import modules.style_lab as sl

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestRefManageV64(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "style"
        (self.folder / "refs").mkdir(parents=True)
        self._old_find = sl._find_style_dir
        self._old_ensure = sl.ensure_lab
        sl._find_style_dir = lambda name: ("custom", self.folder) if name == "测试风格" else None
        sl.ensure_lab = lambda: None

    def tearDown(self):
        sl._find_style_dir = self._old_find
        sl.ensure_lab = self._old_ensure
        self.tmp.cleanup()

    def _write(self, refs, version=1):
        (self.folder / "profile.json").write_text(json.dumps({
            "name": "测试风格", "style_prompt": "p",
            "reference_filenames": refs, "version": version,
        }, ensure_ascii=False), encoding="utf-8")

    def _profile(self):
        return json.loads((self.folder / "profile.json").read_text(encoding="utf-8"))

    def _touch(self, rel):
        p = self.folder / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        return p

    def test_add_reference_version_and_file(self):
        self._write([])
        out = sl.add_reference("测试风格", Image.new("RGB", (48, 32), "red"))
        self.assertEqual(out["reference_filenames"], ["refs/001.jpg"])
        self.assertEqual(out["version"], 2)
        self.assertTrue((self.folder / "refs" / "001.jpg").is_file())
        self.assertTrue(out.get("updated_at"))

    def test_add_max_refs(self):
        self._write([f"refs/{i:03d}.jpg" for i in range(1, 7)])
        with self.assertRaises(sl.StyleLabError):
            sl.add_reference("测试风格", Image.new("RGB", (8, 8)), max_refs=6)
        self.assertEqual(len(self._profile()["reference_filenames"]), 6)

    def test_add_number_collision(self):
        self._write([])
        self._touch("refs/001.jpg")  # 磁盘已有但 profile 未记录
        out = sl.add_reference("测试风格", Image.new("RGB", (8, 8)))
        self.assertEqual(out["reference_filenames"], ["refs/002.jpg"])
        self.assertTrue((self.folder / "refs" / "002.jpg").is_file())

    def test_remove_last_and_file(self):
        self._write(["refs/001.jpg"])
        self._touch("refs/001.jpg")
        out = sl.remove_reference("测试风格", "refs/001.jpg")
        self.assertEqual(out["reference_filenames"], [])
        self.assertEqual(out["version"], 2)
        self.assertFalse((self.folder / "refs" / "001.jpg").exists())

    def test_remove_missing_entry_and_file(self):
        with self.assertRaises(sl.StyleLabError):
            sl.remove_reference("测试风格", "refs/999.jpg")
        self._write(["refs/002.jpg"])  # 条目在、文件不在
        out = sl.remove_reference("测试风格", "refs/002.jpg")
        self.assertEqual(out["reference_filenames"], [])

    def test_remove_path_traversal(self):
        self._write(["refs/001.jpg"])
        for bad in ("../x.jpg", "other/a.jpg", "refs/../a.jpg", "refs/.."):
            with self.assertRaises(sl.StyleLabError):
                sl.remove_reference("测试风格", bad)

    def test_set_cover(self):
        self._write(["refs/001.jpg", "refs/002.jpg", "refs/003.jpg"])
        out = sl.set_cover_reference("测试风格", "refs/003.jpg")
        self.assertEqual(out["reference_filenames"],
                         ["refs/003.jpg", "refs/001.jpg", "refs/002.jpg"])
        self.assertEqual(out["version"], 2)
        with self.assertRaises(sl.StyleLabError):
            sl.set_cover_reference("测试风格", "refs/999.jpg")

    def test_dedupe_in_profile(self):
        self._write(["refs/001.jpg", "refs/001.jpg", "refs/002.jpg"])
        out = sl.set_cover_reference("测试风格", "refs/002.jpg")
        self.assertEqual(out["reference_filenames"], ["refs/002.jpg", "refs/001.jpg"])
        out2 = sl.remove_reference("测试风格", "refs/001.jpg")
        self.assertEqual(out2["reference_filenames"], ["refs/002.jpg"])

    def test_ui_wiring(self):
        self.assertIn('style_ref_files = gr.Files(', SRC)
        self.assertIn('label="添加参考图（可多选）", file_types=["image"]', SRC)
        self.assertIn('label="参考图", choices=[], value=None', SRC)
        self.assertIn('"🖼 设为封面"', SRC)
        self.assertIn('"🗑 删除所选"', SRC)
        self.assertIn("MAX_STYLE_REFS = 6", SRC)
        self.assertIn("⚠️ 再点一次确认删除", SRC)
        self.assertIn("style_ref_timer = gr.Timer(4, active=False)", SRC)
        self.assertIn("style_lab.add_reference(name, im, max_refs=MAX_STYLE_REFS)", SRC)


if __name__ == "__main__":
    unittest.main()
