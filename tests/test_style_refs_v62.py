"""v62 风格参考图参与渲染 / 详情缩略图 / 空态边框：mock 请求体断言，零真实 API。"""
import base64
import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import app
import modules.stylize as st
import modules.style_lab as sl

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text(encoding="utf-8")


def _b64_png(color="red", size=(8, 8)) -> str:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


class _Resp:
    status_code = 200

    def __init__(self, b64):
        self._b64 = b64

    def json(self):
        return {"data": [{"b64_json": self._b64}]}


class TestStyleRefsV62(unittest.TestCase):
    def setUp(self):
        self._key, self._ep = st.ARK_API_KEY, st.ARK_EP_SEEDREAM
        st.ARK_API_KEY, st.ARK_EP_SEEDREAM = "test-key", "test-ep"
        self._post = st.requests.post
        self.captured = {}
        b64 = _b64_png()

        def fake_post(url, json=None, headers=None, timeout=None):
            self.captured.update(json)
            return _Resp(b64)

        st.requests.post = fake_post

    def tearDown(self):
        st.ARK_API_KEY, st.ARK_EP_SEEDREAM = self._key, self._ep
        st.requests.post = self._post

    def _run(self, refs):
        img = Image.new("RGB", (32, 32), "white")
        st.stylize(img, "水彩", extra="", mode="轻量", style_refs=refs)
        return self.captured

    def test_two_refs(self):
        refs = [Image.new("RGB", (16, 16), "red"), Image.new("RGB", (16, 16), "blue")]
        p = self._run(refs)
        self.assertEqual(len(p["image"]), 3)
        self.assertIn("另附 2 张同风格质感参考图", p["prompt"])
        self.assertIn("只提取其色彩方案", p["prompt"])
        self.assertIn("不得把其中的具体人物、动物、花鸟、建筑、文字或构图照搬进结果", p["prompt"])

    def test_no_refs_prompt_identical(self):
        expected = st.PROMPT_TEMPLATE_STANDARD.format(style="水彩", extra="")
        p = self._run(None)
        self.assertEqual(len(p["image"]), 1)
        self.assertEqual(p["prompt"], expected)
        self.assertNotIn("同风格样图", p["prompt"])

    def test_broken_ref_skipped(self):
        refs = [Path("Z:/definitely/missing.jpg"), Image.new("RGB", (16, 16), "green")]
        p = self._run(refs)
        self.assertEqual(len(p["image"]), 2)
        self.assertIn("另附 1 张同风格质感参考图", p["prompt"])

    def test_third_ref_ignored(self):
        refs = [Image.new("RGB", (8, 8), c) for c in ("red", "green", "blue")]
        p = self._run(refs)
        self.assertEqual(len(p["image"]), 3)
        self.assertIn("另附 2 张同风格质感参考图", p["prompt"])

    def test_get_style_refs_helper(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "refs").mkdir()
            (root / "refs" / "a.jpg").write_bytes(b"x")
            (root / "refs" / "b.jpg").write_bytes(b"x")
            old_get, old_find = sl.get_style, sl._find_style_dir
            sl.get_style = lambda name: {"reference_filenames": ["refs/a.jpg", "refs/missing.jpg", "refs/b.jpg"]}
            sl._find_style_dir = lambda name: ("builtin", root)
            try:
                self.assertEqual(len(sl.get_style_refs("x")), 2)
                self.assertEqual(len(sl.get_style_refs("x", limit=1)), 1)
            finally:
                sl.get_style, sl._find_style_dir = old_get, old_find

    def test_app_wiring_and_status(self):
        self.assertIn("style_lab.get_style_refs(style_name, limit=2)", SRC)
        self.assertIn("style_refs=refs", SRC)
        self.assertIn("参考图 {len(refs)} 张", SRC)

    def test_style_detail_refs_ui(self):
        self.assertIn('style_refs_row', SRC)
        self.assertIn("style_refs_gallery = gr.Gallery(", SRC)
        self.assertIn("style_refs_count, style_refs_gallery, style_refs_row,\n                 style_ref_picker, style_ref_manage_row]", SRC)

    def test_works_empty_single_dashed(self):
        self.assertIn("#works_view .gr-group:has(.lib_empty){", SRC)
        self.assertIn("border:none!important", SRC)


if __name__ == "__main__":
    unittest.main()
