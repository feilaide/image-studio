"""v85-137：元素角色库「🌐 联网找图」面板（纯函数 + 源码断言）。全离线，不联网。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import gradio as gr
gr.Blocks.launch = lambda *a, **k: None

import app
from modules import elements, meme


def _make_jpg(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    Image.new("RGB", (24, 24), (200, 160, 120)).save(path, "JPEG")
    return path


class TestWebCollect(unittest.TestCase):

    def test_empty_query(self):
        gallery, status, state = app._web_collect("   ")
        self.assertEqual(gallery, [])
        self.assertIn("⚠️", status)
        self.assertEqual(state["items"], [])

    def test_two_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp)
            p1 = _make_jpg(box, "a.jpg")
            p2 = _make_jpg(box, "b.jpg")
            seen = {}

            def fake_collect(query, *, work_dir, limit=8):
                seen["query"] = query
                seen["work_dir"] = Path(work_dir)
                seen["limit"] = limit
                return [
                    {"path": str(p1), "title": "塔菲 1", "purl": "https://src/1", "murl": "https://x/1.jpg"},
                    {"path": str(p2), "title": "塔菲 2", "purl": "https://src/2", "murl": "https://x/2.jpg"},
                ]

            with patch.object(app, "_WEBIMG_DIR", box / "outputs" / "_webimg"):
                gallery, status, state = app._web_collect("永雏塔菲", collect_fn=fake_collect)

            self.assertEqual(len(gallery), 2)
            self.assertEqual(gallery[0][0], str(p1))
            self.assertTrue(gallery[0][1].startswith("1 · "), gallery[0][1])
            self.assertIn("找到 2 张候选", status)
            self.assertEqual(len(state["items"]), 2)
            self.assertIsNone(state["picked"])
            self.assertEqual(state["query"], "永雏塔菲")
            # 候选目录落在 outputs/_webimg/<时间戳>_<slug> 下
            self.assertIn("_webimg", str(seen["work_dir"]))
            self.assertIn("_永雏塔菲", seen["work_dir"].name)
            self.assertEqual(seen["limit"], 8)

    def test_no_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(app, "_WEBIMG_DIR", Path(tmp) / "_webimg"):
                gallery, status, state = app._web_collect("没人要的梗", collect_fn=lambda *a, **k: [])
            self.assertEqual(gallery, [])
            self.assertIn("没搜到候选", status)
            self.assertEqual(state["items"], [])

    def test_collect_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            def boom(*a, **k):
                raise RuntimeError("net down")

            with patch.object(app, "_WEBIMG_DIR", Path(tmp) / "_webimg"):
                gallery, status, state = app._web_collect("x", collect_fn=boom)
            self.assertEqual(gallery, [])
            self.assertIn("没搜到候选", status)


class TestWebPick(unittest.TestCase):

    def test_pick_index(self):
        state = {"items": [{"title": "甲"}, {"title": "乙"}], "picked": None, "query": "q"}
        new_state, status = app._web_pick(state, 1)
        self.assertEqual(new_state["picked"], 1)
        self.assertIn("已选第 2 张", status)
        self.assertIn("乙", status)
        # 兼容 Gradio 传 [int]
        new_state2, _ = app._web_pick(state, [0])
        self.assertEqual(new_state2["picked"], 0)

    def test_pick_out_of_range(self):
        state = {"items": [{"title": "甲"}], "picked": None, "query": "q"}
        new_state, status = app._web_pick(state, 5)
        self.assertIsNone(new_state["picked"])
        self.assertIn("⚠️", status)


class TestSaveWebPick(unittest.TestCase):

    def _state(self, path: Path, purl="https://src/page"):
        return {"items": [{"path": str(path), "title": "塔菲", "purl": purl,
                           "murl": "https://x/1.jpg"}],
                "picked": 0, "query": "永雏塔菲"}

    def test_save_as_character(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp)
            img = _make_jpg(box, "cand.jpg")
            chars = box / "characters"
            with patch.object(meme, "CHAR_DIR", chars):
                status, ok = app._save_web_pick(self._state(img), "永雏塔菲", "存为角色")
            self.assertTrue(ok, status)
            self.assertIn("已存为角色", status)
            self.assertTrue((chars / "永雏塔菲.jpg").exists())

    def test_save_as_element(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp)
            img = _make_jpg(box, "cand.jpg")
            elem_dir = box / "elements"
            with patch.object(elements, "ELEM_DIR", elem_dir), \
                    patch.object(elements, "DB_PATH", elem_dir / ".db.json"):
                status, ok = app._save_web_pick(self._state(img, "https://src/abc"), "塔菲元素", "存为元素")
                self.assertTrue(ok, status)
                self.assertIn("已导入元素", status)
                names = {e["name"]: e for e in elements.list_elements()}
                self.assertIn("塔菲元素", names)
                self.assertEqual(names["塔菲元素"]["source"], "https://src/abc")
                ref = names["塔菲元素"]["reference_filename"]
                self.assertTrue((elem_dir / ref).exists())

    def test_no_pick(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp)
            chars = box / "characters"
            state = {"items": [{"path": str(_make_jpg(box, "c.jpg"))}], "picked": None, "query": "q"}
            with patch.object(meme, "CHAR_DIR", chars):
                status, ok = app._save_web_pick(state, "名字", "存为角色")
            self.assertFalse(ok)
            self.assertIn("⚠️", status)
            self.assertFalse(chars.exists())

    def test_empty_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp)
            img = _make_jpg(box, "c.jpg")
            chars = box / "characters"
            with patch.object(meme, "CHAR_DIR", chars):
                status, ok = app._save_web_pick(self._state(img), "   ", "存为角色")
            self.assertFalse(ok)
            self.assertIn("名字", status)
            self.assertFalse(chars.exists())

    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = {"items": [{"path": str(Path(tmp) / "gone.jpg")}],
                     "picked": 0, "query": "q"}
            status, ok = app._save_web_pick(state, "名字", "存为角色")
            self.assertFalse(ok)
            self.assertIn("⚠️", status)


class TestElemWebSource(unittest.TestCase):
    """app.py 里组件与绑定都在。"""

    def test_components(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        for token in ("elem_web_btn", "elem_web_panel", "elem_web_gallery",
                      "elem_web_save", "elem_web_query", "elem_web_kind",
                      "elem_web_state"):
            self.assertIn(token, src)
        self.assertIn("elem_web_btn.click(", src)
        self.assertIn("elem_web_gallery.select(", src)
        self.assertIn("elem_web_save.click(", src)
        self.assertIn("🌐 联网找图", src)

    def test_uses_image_search(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn("from modules import image_search", src)
        self.assertIn("image_search.collect_images", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
