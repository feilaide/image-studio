"""v85-136：联网找图基础模块（Bing 图片结果解析 / 候选下载 / collect 串联）。全离线，不联网。"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from modules import image_search as s


def _item(murl: str, title: str = "示例", **extra) -> str:
    """拼一个 Bing 图片结果里的 <a class="iusc" m="..."> 标签（属性值做 HTML 转义）。"""
    meta = {"murl": murl, "turl": extra.get("turl", ""),
            "purl": extra.get("purl", ""), "t": title}
    raw = json.dumps(meta, ensure_ascii=False).replace('"', "&quot;")
    return '<a class="iusc" m="%s">' % raw


class _FakeResp:
    """假响应：够 download_image / search_images 用。"""

    def __init__(self, *, status_code=200, text="", content=b"", chunk=64 * 1024):
        self.status_code = status_code
        self.text = text
        self.content = content
        self.headers = {"Content-Type": "image/png"}
        self._chunk = chunk
        self.closed = False

    def iter_content(self, chunk_size=64 * 1024):
        data = self.content
        step = chunk_size or self._chunk
        for i in range(0, len(data), step):
            yield data[i:i + step]

    def close(self):
        self.closed = True


def _png_bytes(size=(32, 32)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (120, 180, 220)).save(buf, "PNG")
    return buf.getvalue()


class TestParseImageResults(unittest.TestCase):

    def test_two_items_with_escaped_meta(self):
        page = (
            _item("https://img.example.com/a.jpg?x=1&amp;y=2", "塔菲 表情包 1",
                  turl="https://t.example.com/a.jpg", purl="https://src.example.com/a")
            + _item("https://img.example.com/b.jpg", "  塔菲   表情包 2  ")
        )
        items = s.parse_image_results(page)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["murl"], "https://img.example.com/a.jpg?x=1&y=2")
        self.assertEqual(items[0]["title"], "塔菲 表情包 1")
        self.assertEqual(items[0]["purl"], "https://src.example.com/a")
        self.assertEqual(items[1]["title"], "塔菲 表情包 2")   # 空白被压平

    def test_dedupe_and_bad_scheme(self):
        page = (
            _item("https://img.example.com/a.jpg")
            + _item("https://img.example.com/a.jpg")          # 重复
            + _item("javascript:void(0)")                      # 非 http
            + _item("ftp://img.example.com/c.jpg")             # 非 http
        )
        items = s.parse_image_results(page)
        self.assertEqual([it["murl"] for it in items], ["https://img.example.com/a.jpg"])

    def test_blocked_title_skipped(self):
        page = _item("https://img.example.com/a.jpg", "porn 图") + _item(
            "https://img.example.com/b.jpg", "正常图")
        items = s.parse_image_results(page)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["murl"], "https://img.example.com/b.jpg")

    def test_bad_json_skipped(self):
        page = ('<a class="iusc" m="{不是JSON">坏</a>'
                '<a class="iusc">缺 m</a>'
                + _item("https://img.example.com/ok.jpg", "好图"))
        items = s.parse_image_results(page)
        self.assertEqual(len(items), 1)

    def test_max_results(self):
        page = "".join(_item(f"https://img.example.com/{i}.jpg") for i in range(5))
        self.assertEqual(len(s.parse_image_results(page, max_results=1)), 1)
        self.assertEqual(len(s.parse_image_results(page, max_results=3)), 3)


class TestSearchImages(unittest.TestCase):

    def test_ok(self):
        page = _item("https://img.example.com/a.jpg", "图 1") + _item(
            "https://img.example.com/b.jpg", "图 2")
        items = s.search_images("永雏塔菲", get_fn=lambda *a, **k: _FakeResp(text=page))
        self.assertEqual(len(items), 2)

    def test_non_200(self):
        items = s.search_images("x", get_fn=lambda *a, **k: _FakeResp(status_code=403))
        self.assertEqual(items, [])

    def test_exception(self):
        def boom(*a, **k):
            raise s.requests.ConnectionError("no net")
        self.assertEqual(s.search_images("x", get_fn=boom), [])

    def test_empty_query(self):
        self.assertEqual(s.search_images("   ", get_fn=lambda *a, **k: _FakeResp()), [])


class TestDownloadImage(unittest.TestCase):

    def test_png_saved_as_jpg(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "cand"
            resp = _FakeResp(content=_png_bytes())
            path = s.download_image("https://img.example.com/a.png", dest,
                                    get_fn=lambda *a, **k: resp)
            self.assertIsNotNone(path)
            self.assertTrue(path.exists())
            self.assertEqual(path.suffix, ".jpg")
            with Image.open(path) as img:
                self.assertEqual(img.format, "JPEG")
            self.assertTrue(resp.closed)

    def test_non_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            resp = _FakeResp(content=b"<html>not an image</html>")
            self.assertIsNone(
                s.download_image("https://img.example.com/a.jpg", Path(tmp),
                                 get_fn=lambda *a, **k: resp))

    def test_404(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(
                s.download_image("https://img.example.com/a.jpg", Path(tmp),
                                 get_fn=lambda *a, **k: _FakeResp(status_code=404)))

    def test_too_large(self):
        with tempfile.TemporaryDirectory() as tmp:
            resp = _FakeResp(content=_png_bytes())
            self.assertIsNone(
                s.download_image("https://img.example.com/a.jpg", Path(tmp),
                                 max_bytes=10, get_fn=lambda *a, **k: resp))

    def test_bad_scheme(self):
        self.assertIsNone(s.download_image("javascript:void(0)", Path(tempfile.gettempdir())))


class TestCollectImages(unittest.TestCase):

    def test_skip_failed_and_fill(self):
        found = [
            {"title": "坏图", "murl": "https://x/1.jpg", "purl": "p1"},
            {"title": "好图 A", "murl": "https://x/2.jpg", "purl": "p2"},
            {"title": "好图 B", "murl": "https://x/3.jpg", "purl": "p3"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp)

            def fake_search(query, max_results=10, **_):
                return found

            def fake_download(murl, dest_dir):
                if murl.endswith("1.jpg"):
                    return None                     # 第一条下载失败
                dest = Path(dest_dir) / (murl.rsplit("/", 1)[-1])
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(b"x")
                return dest

            items = s.collect_images("永雏塔菲", work_dir=box, limit=2,
                                     search_fn=fake_search, download_fn=fake_download)
            self.assertEqual(len(items), 2)
            self.assertEqual([it["title"] for it in items], ["好图 A", "好图 B"])
            for key in ("path", "title", "purl", "murl"):
                self.assertIn(key, items[0])
            self.assertTrue(Path(items[0]["path"]).exists())

    def test_empty(self):
        self.assertEqual(
            s.collect_images("x", work_dir=tempfile.gettempdir(),
                             search_fn=lambda *a, **k: [], download_fn=lambda *a, **k: None),
            [],
        )

    def test_search_raises(self):
        def boom(*a, **k):
            raise RuntimeError("boom")
        self.assertEqual(s.collect_images("x", work_dir=tempfile.gettempdir(), search_fn=boom), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
