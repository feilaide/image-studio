"""v61 作品库：扫描规则 / 删除白名单 / 两步确认 / 视图与 CSS。"""
import os
import tempfile
import time
import unittest
from pathlib import Path

import app

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


class TestWorksV61(unittest.TestCase):
    def test_sidebar_entry(self):
        self.assertIn('nav_works_btn = gr.Button("🖼 作品库", elem_classes=["sidebar-nav"])', SRC)
        self.assertGreater(SRC.index('nav_works_btn = gr.Button'), SRC.index('nav_elem_btn = gr.Button'))

    def test_view_structure(self):
        self.assertIn('elem_id="works_view"', SRC)
        self.assertIn('### 🖼 还没有作品', SRC)
        self.assertIn('works_count = gr.Markdown("共 0 张"', SRC)
        i = SRC.index('works_gallery = gr.Gallery(')
        seg = SRC[i:i + 260]
        self.assertIn('elem_classes=["lib_gallery"]', seg)
        self.assertIn('columns=4, height=560', seg)

    def test_collect_works_rules(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name in ("a.jpg", "b.PNG", "c.webp", "note.json", "_test.jpg", "noext"):
                (root / name).write_bytes(b"x")
            now = time.time()
            os.utime(root / "a.jpg", (now - 30, now - 30))
            os.utime(root / "c.webp", (now - 10, now - 10))
            os.utime(root / "b.PNG", (now, now))
            files, total = app._collect_works(root)
            names = [p.name for p in files]
            self.assertEqual(total, 3)
            self.assertEqual(names, ["b.PNG", "c.webp", "a.jpg"])  # mtime 倒序
            self.assertNotIn("_test.jpg", names)
            self.assertNotIn("note.json", names)
            limited, total2 = app._collect_works(root, limit=2)
            self.assertEqual(len(limited), 2)
            self.assertEqual(total2, 3)

    def test_delete_whitelist(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            good = root / "ok.jpg"
            good.write_bytes(b"x")
            under = root / "_skip.jpg"
            under.write_bytes(b"x")
            txt = root / "note.txt"
            txt.write_text("x")
            outside = Path(d).parent / "outside_v61.jpg"
            self.assertTrue(app._is_deletable_work(good, root))
            self.assertFalse(app._is_deletable_work(under, root))
            self.assertFalse(app._is_deletable_work(txt, root))
            self.assertFalse(app._is_deletable_work(outside, root))
            self.assertFalse(app._is_deletable_work(root / "missing.jpg", root))

    def test_two_step_delete(self):
        self.assertIn("⚠️ 再点一次确认删除", SRC)
        self.assertIn("works_timer = gr.Timer(3, active=False)", SRC)
        self.assertIn("gr.update(active=True)", SRC)
        self.assertIn("_is_deletable_work(path)", SRC)
        self.assertIn("Path(path).unlink()", SRC)
        self.assertIn("✅ 已删除 ", SRC)

    def test_css_and_empty(self):
        self.assertIn("#view_switcher.show-works > #works_view{display:flex;}", SRC)
        self.assertIn("#works_view .grid-container{", SRC)
        self.assertIn('elem_classes=["lib_empty"], visible=False', SRC)
        self.assertIn('elem_classes=["lib_detail_img"]', SRC)


if __name__ == "__main__":
    unittest.main()
