"""D0 公开试用 Demo 的纯函数与回调测试（不启动服务、不请求真实 API）。"""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import Image

import demo_app
from modules.stylize import StylizeError

BRANDS = ["吉卜力", "皮克斯", "迪士尼", "新海诚"]


def _img(color="red", size=(64, 64)):
    return Image.new("RGB", size, color)


class DemoAppTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.usage = self.tmp / "demo_usage.json"
        self.events = self.tmp / "demo_events.jsonl"
        self.feedback = self.tmp / "demo_feedback.jsonl"
        self.exports = self.tmp / "exports"
        self._patches = [
            patch.object(demo_app, "DEMO_USAGE_PATH", self.usage),
            patch.object(demo_app, "DEMO_EVENTS_PATH", self.events),
            patch.object(demo_app, "DEMO_FEEDBACK_PATH", self.feedback),
            patch.object(demo_app, "EXPORT_DIR", self.exports),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self._tmp.cleanup()

    # 1 ------------------------------------------------------------
    def test_module_imports_without_server(self):
        self.assertTrue(callable(demo_app.generate))
        self.assertTrue(callable(demo_app.submit_feedback))
        self.assertTrue(hasattr(demo_app, "demo"))
        self.assertEqual(demo_app.DAILY_LIMIT, 40)
        self.assertEqual(demo_app.SESSION_LIMIT, 2)
        self.assertEqual(demo_app.DEMO_USAGE_PATH, self.usage)

    # 2 ------------------------------------------------------------
    def test_style_whitelist(self):
        self.assertEqual(len(demo_app.STYLE_CHOICES), 5)
        self.assertEqual(demo_app.STYLE_CHOICES,
                         ["古典油画", "国风工笔", "水彩", "电影感", "赛博朋克"])
        blob = " ".join(demo_app.STYLE_CHOICES) + " ".join(
            demo_app.STYLE_PROMPTS.values())
        for brand in BRANDS:
            self.assertNotIn(brand, blob)

    # 3 ------------------------------------------------------------
    def test_consume_quota_limit_and_daily_reset(self):
        ok, msg = demo_app._consume_quota(self.usage)
        self.assertTrue(ok)
        self.assertEqual(msg, "")
        self.assertEqual(demo_app._load_usage(self.usage)["count"], 1)

        demo_app._save_usage(self.usage, {"date": demo_app._today(),
                                          "count": demo_app.DAILY_LIMIT})
        ok, msg = demo_app._consume_quota(self.usage)
        self.assertFalse(ok)
        self.assertIn("额度", msg)
        self.assertEqual(demo_app._load_usage(self.usage)["count"],
                         demo_app.DAILY_LIMIT)

        demo_app._save_usage(self.usage, {"date": "2000-01-01", "count": 40})
        ok, _ = demo_app._consume_quota(self.usage)
        self.assertTrue(ok)
        data = demo_app._load_usage(self.usage)
        self.assertEqual(data["date"], demo_app._today())
        self.assertEqual(data["count"], 1)

        used, left = demo_app._quota_snapshot(self.usage, 0)
        self.assertEqual((used, left), (1, demo_app.DAILY_LIMIT - 1))

    # 4 ------------------------------------------------------------
    def test_validate_inputs(self):
        self.assertEqual(demo_app._validate_inputs(None, "水彩", 0),
                         demo_app.STATUS_EMPTY)
        self.assertIn("风格", demo_app._validate_inputs(_img(), "吉卜力", 0))
        self.assertEqual(demo_app._validate_inputs(_img(), "水彩", 2),
                         demo_app.STATUS_SESSION_OUT)
        self.assertEqual(demo_app._validate_inputs(_img(), "水彩", 3),
                         demo_app.STATUS_SESSION_OUT)
        self.assertIsNone(demo_app._validate_inputs(_img(), "水彩", 1))
        self.assertIsNone(demo_app._validate_inputs(_img(), "赛博朋克", 0))

    # 5 ------------------------------------------------------------
    def test_generate_success(self):
        out_img = _img("blue")
        with patch.object(demo_app.stylize, "stylize",
                          return_value=out_img) as m:
            res = demo_app.generate(_img(), "水彩", "轻量", 0, None)
        self.assertEqual(len(res), 10)
        result, before, after, status, session, quota, cmp = res[:7]
        self.assertIs(result, out_img)
        self.assertIsNotNone(before)
        self.assertIs(after, out_img)
        self.assertTrue(status.startswith("完成"))
        self.assertEqual(session, 1)
        self.assertIn("今日还剩", quota)
        self.assertIs(cmp.get("visible"), True)
        self.assertEqual(m.call_count, 1)

        lines = self.events.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)
        ev = json.loads(lines[0])
        self.assertEqual(set(ev), {"ts", "style", "mode", "ok", "seconds"})
        self.assertEqual(ev["style"], "水彩")
        self.assertEqual(ev["mode"], "轻量")
        self.assertIs(ev["ok"], True)

    # 6 ------------------------------------------------------------
    def test_generate_stylize_error(self):
        with patch.object(demo_app.stylize, "stylize",
                          side_effect=StylizeError("模型忙，请稍后再试")):
            res = demo_app.generate(_img(), "电影感", "彻底", 1, None)
        result, before, after, status, session, quota, cmp = res[:7]
        self.assertIsNone(result)
        self.assertIsNone(before)
        self.assertIsNone(after)
        self.assertIn("失败", status)
        self.assertIn("模型忙", status)
        self.assertIn("再点一次生成", status)
        self.assertEqual(session, 1)
        self.assertIs(cmp.get("visible"), False)
        self.assertIs(res[7].get("visible"), False)
        self.assertIs(res[8].get("visible"), False)
        self.assertIs(res[9].get("visible"), True)
        ev = json.loads(self.events.read_text(encoding="utf-8").strip())
        self.assertIs(ev["ok"], False)

    # 7 ------------------------------------------------------------
    def test_generate_blocked_when_daily_quota_used_up(self):
        demo_app._save_usage(self.usage, {"date": demo_app._today(),
                                          "count": demo_app.DAILY_LIMIT})
        with patch.object(demo_app.stylize, "stylize") as m:
            res = demo_app.generate(_img(), "水彩", "轻量", 0, None)
        m.assert_not_called()
        self.assertIn("今天", res[3])
        self.assertEqual(res[4], 0)
        self.assertIs(res[6].get("visible"), False)
        self.assertFalse(self.events.exists())

    # 8 ------------------------------------------------------------
    def test_submit_feedback(self):
        msg, text = demo_app.submit_feedback("结果质量", "想更锐利一点")
        self.assertIn("收到", msg)
        self.assertEqual(text, "")
        lines = self.feedback.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)
        row = json.loads(lines[0])
        self.assertEqual(set(row), {"ts", "choice", "text"})
        self.assertEqual(row["choice"], "结果质量")
        self.assertNotIn("ip", row)

        demo_app.submit_feedback("生成速度", "长" * 800)
        rows = self.feedback.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(json.loads(rows[1])["text"]), 500)

        msg, text = demo_app.submit_feedback("", "没有选项")
        self.assertIn("选一个", msg)
        self.assertIsInstance(text, dict)
        rows = self.feedback.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(rows), 2)

    # 9 ------------------------------------------------------------
    def test_pick_sample_only_fills_input(self):
        with patch.object(demo_app.stylize, "stylize") as m:
            path, status, result, cmp, save_res, save_cmp, retry = \
                demo_app._pick_sample(SimpleNamespace(index=1))
        m.assert_not_called()
        self.assertTrue(path.endswith("style_sample_corgi.jpg"))
        self.assertIn("柯基", status)
        self.assertIsNone(result)
        self.assertIs(cmp.get("visible"), False)
        self.assertIs(save_res.get("visible"), False)
        self.assertIs(save_cmp.get("visible"), False)
        self.assertIs(retry.get("visible"), False)

        bad = demo_app._pick_sample(SimpleNamespace(index=99))
        self.assertEqual(len(bad), 7)
        self.assertIsInstance(bad[0], dict)

    # 10 D1.1 ------------------------------------------------------
    def test_upload_js_markers(self):
        js = demo_app.UPLOAD_JS
        for mark in ("1280", "0.78", "createImageBitmap", "upload-container",
                     "DataTransfer", "400 * 1024", "image/jpeg",
                     "preventDefault", "stopImmediatePropagation",
                     "dispatchEvent", "isCompressed"):
            self.assertIn(mark, js)
        self.assertNotIn("http://", js)
        self.assertNotIn("fetch(", js)

    def test_upload_js_small_file_and_fallback(self):
        js = demo_app.UPLOAD_JS
        # 小文件直接放行，不重复编码
        self.assertIn("if (file.size <= THRESHOLD) return;", js)
        # 压缩失败也必须派发原文件，不能卡住上传
        self.assertIn("out = file;", js)
        self.assertIn('input.dispatchEvent(new Event("change"', js)
        self.assertIn("input.dataset.isCompressed = \"1\"", js)

    # 11 D1.2 ------------------------------------------------------
    def test_extra_reason_and_clean(self):
        self.assertIsNone(demo_app._extra_reason(""))
        self.assertIsNone(demo_app._extra_reason(None))
        self.assertIsNone(demo_app._extra_reason("暖色胶片、低饱和"))
        for word in ("吉卜力", "新海诚"):
            self.assertIn("不适合", demo_app._extra_reason(f"想要{word}的感觉"))
        self.assertIn("120", demo_app._extra_reason("长" * 121))

        self.assertEqual(demo_app._clean_extra(None), "")
        self.assertEqual(demo_app._clean_extra("  暖色胶片  "), "暖色胶片")
        self.assertEqual(len(demo_app._clean_extra("长" * 300)), 120)
        self.assertEqual(demo_app.EXTRA_MAX, 120)

    def test_generate_passes_extra_to_stylize(self):
        out_img = _img("blue")
        with patch.object(demo_app.stylize, "stylize",
                          return_value=out_img) as m:
            res = demo_app.generate(_img(), "水彩", "轻量", 0, "", None)
        self.assertEqual(m.call_args.kwargs.get("extra"), "")
        self.assertTrue(res[3].startswith("完成"))

        with patch.object(demo_app.stylize, "stylize",
                          return_value=out_img) as m2:
            res2 = demo_app.generate(_img(), "水彩", "轻量", 0,
                                     "暖色胶片、低饱和", None)
        self.assertEqual(m2.call_args.kwargs.get("extra"), "暖色胶片、低饱和")
        self.assertIn("补充「暖色胶片、低饱和」", res2[3])

    def test_generate_rejects_blocked_extra(self):
        with patch.object(demo_app.stylize, "stylize") as m:
            res = demo_app.generate(_img(), "水彩", "轻量", 0,
                                    "做成吉卜力的样子", None)
        m.assert_not_called()
        self.assertIn("不适合", res[3])
        self.assertIs(res[6].get("visible"), False)

    def test_generate_rejects_overlong_extra(self):
        with patch.object(demo_app.stylize, "stylize") as m:
            res = demo_app.generate(_img(), "水彩", "轻量", 0, "长" * 121, None)
        m.assert_not_called()
        self.assertIn("120", res[3])

    # 12 D1.3 ------------------------------------------------------
    def test_stale_generation_is_dropped(self):
        out_img = _img("blue")
        req = SimpleNamespace(session_hash="d1-stale-case")

        def fake(img, prompt, extra="", mode="轻量", style_refs=None):
            demo_app._bump_epoch(req)   # 模拟生成中用户换了图
            return out_img

        with patch.object(demo_app.stylize, "stylize", side_effect=fake):
            res = demo_app.generate(_img(), "水彩", "轻量", 0, "", req)
        self.assertIsNot(res[0], out_img)
        self.assertIn("换了图", res[3])
        self.assertEqual(res[4], 0)
        ev = json.loads(self.events.read_text(encoding="utf-8").strip())
        self.assertIs(ev["ok"], False)

    def test_epoch_helpers(self):
        req = SimpleNamespace(session_hash="d1-epoch")
        base = demo_app._get_epoch(req)
        self.assertEqual(demo_app._bump_epoch(req), base + 1)
        self.assertEqual(demo_app._get_epoch(req), base + 1)
        self.assertEqual(demo_app._bump_epoch(None),
                         demo_app._get_epoch(None))

    # 13 D2 --------------------------------------------------------
    def test_style_refs_available_for_all_styles(self):
        self.assertEqual(demo_app.STYLE_REF_LIMIT, 2)
        for name in demo_app.STYLE_CHOICES:
            refs = demo_app._style_refs(name)
            self.assertGreaterEqual(len(refs), 1, name)
            self.assertLessEqual(len(refs), demo_app.STYLE_REF_LIMIT)
            for ref in refs:
                self.assertTrue(Path(ref).is_file(), ref)

    def test_style_refs_failure_returns_empty(self):
        with patch.object(demo_app.style_lab, "get_style_refs",
                          side_effect=RuntimeError("boom")):
            self.assertEqual(demo_app._style_refs("水彩"), [])

    def test_generate_passes_style_refs(self):
        out_img = _img("blue")
        with patch.object(demo_app.stylize, "stylize",
                          return_value=out_img) as m:
            res = demo_app.generate(_img(), "国风工笔", "彻底", 0,
                                    "换姿势、红色为主、国风高雅", None)
        refs = m.call_args.kwargs.get("style_refs")
        self.assertTrue(refs)
        self.assertLessEqual(len(refs), demo_app.STYLE_REF_LIMIT)
        self.assertIn("参考图 2 张", res[3])
        self.assertEqual(res[4], 1)

    def test_generate_still_works_when_refs_empty(self):
        out_img = _img("blue")
        with patch.object(demo_app, "_style_refs", return_value=[]), \
             patch.object(demo_app.stylize, "stylize",
                          return_value=out_img) as m:
            res = demo_app.generate(_img(), "水彩", "轻量", 0, "", None)
        self.assertEqual(m.call_args.kwargs.get("style_refs"), [])
        self.assertIn("参考图 0 张", res[3])

    def test_light_mode_blocks_composition_request(self):
        with patch.object(demo_app.stylize, "stylize") as m:
            res = demo_app.generate(_img(), "国风工笔", "轻量", 0,
                                    "换一个姿势", None)
        m.assert_not_called()
        self.assertEqual(res[3], demo_app.STATUS_NEED_DEEP)
        self.assertIn("彻底", res[3])
        self.assertEqual(res[4], 0)
        # 拦截时不扣额度、不写事件
        self.assertFalse(self.usage.exists())
        self.assertFalse(self.events.exists())

    def test_deep_mode_allows_composition_request(self):
        out_img = _img("blue")
        with patch.object(demo_app.stylize, "stylize",
                          return_value=out_img) as m:
            res = demo_app.generate(_img(), "国风工笔", "彻底", 0,
                                    "换一个姿势，红色为主", None)
        m.assert_called_once()
        self.assertEqual(res[4], 1)
        self.assertTrue(res[3].startswith("完成"))

    def test_wants_composition_keywords(self):
        for word in ("姿势", "动作", "转身", "站姿", "坐姿", "躺",
                     "构图", "镜头", "场景", "换一个动作"):
            self.assertTrue(demo_app._wants_composition(f"帮我{word}"), word)
        self.assertFalse(demo_app._wants_composition("暖色胶片、低饱和"))
        self.assertFalse(demo_app._wants_composition(None))
        self.assertFalse(demo_app._wants_composition(""))

    def test_validate_inputs_mode_switch(self):
        self.assertEqual(demo_app._validate_inputs(_img(), "水彩", 0, "换个姿势"),
                         demo_app.STATUS_NEED_DEEP)
        self.assertIsNone(demo_app._validate_inputs(_img(), "水彩", 0,
                                                    "换个姿势", "彻底"))
        self.assertIsNone(demo_app._validate_inputs(_img(), "水彩", 0, "暖色胶片"))

    def test_mode_copy_and_templates(self):
        from modules import stylize as st
        src = Path(demo_app.__file__).read_text(encoding="utf-8")
        # 独立老 demo（demo_app.py）未随 99 号改，仍保留旧的「轻量 / 彻底」文案
        self.assertIn("轻量：保留姿势和构图，只换画风", src)
        self.assertIn("彻底：允许改姿势、构图和场景", src)
        self.assertEqual(demo_app.MODE_CHOICES, ["轻量", "彻底"])
        # 99 号：主产品 stylize 只剩一套标准模板（不再分轻量/彻底）
        standard = st.PROMPT_TEMPLATE_STANDARD
        self.assertFalse(hasattr(st, "PROMPT_TEMPLATE_LIGHT"))
        self.assertFalse(hasattr(st, "PROMPT_TEMPLATE_DEEP"))
        for word in ("主体", "笔触", "重译", "构图", "背景", "视觉冲击力"):
            self.assertIn(word, standard)
        self.assertNotIn("彻底", standard)
        for brand in BRANDS:
            self.assertNotIn(brand, standard)

    # 14 D3 --------------------------------------------------------
    def test_style_refs_prefer_texture_cards(self):
        for name in demo_app.STYLE_CHOICES:
            refs = demo_app._style_refs(name)
            self.assertTrue(refs, name)
            self.assertLessEqual(len(refs), demo_app.STYLE_REF_LIMIT)
            for ref in refs:
                self.assertIn("texture_cards", Path(ref).parts)
                self.assertTrue(Path(ref).is_file(), ref)

    def test_style_refs_falls_back_to_refs_dir(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "refs").mkdir()
            ref = root / "refs" / "001.jpg"
            ref.write_bytes(b"x")
            with patch.object(demo_app.style_lab, "get_style_refs",
                              return_value=[ref]):
                self.assertEqual(demo_app._style_refs("水彩"), [str(ref)])

    def test_style_refs_falls_back_when_cards_empty(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "refs").mkdir()
            (root / "texture_cards").mkdir()
            ref = root / "refs" / "001.jpg"
            ref.write_bytes(b"x")
            with patch.object(demo_app.style_lab, "get_style_refs",
                              return_value=[ref]):
                self.assertEqual(demo_app._style_refs("水彩"), [str(ref)])

    # 15 D4.1 ------------------------------------------------------
    def test_public_style_gate(self):
        self.assertEqual(demo_app.PUBLIC_STYLE_CHOICES,
                         ["古典油画", "水彩", "电影感", "赛博朋克"])
        self.assertEqual(len(demo_app.PUBLIC_STYLE_CHOICES), 4)
        self.assertNotIn("国风工笔", demo_app.PUBLIC_STYLE_CHOICES)
        self.assertEqual(demo_app.DEFAULT_STYLE, "水彩")
        self.assertEqual(len(demo_app.STYLE_CHOICES), 5)
        self.assertTrue(demo_app._style_refs("国风工笔"))
        values = [c[1] if isinstance(c, tuple) else c
                  for c in demo_app.style_dd.choices]
        self.assertEqual(values, demo_app.PUBLIC_STYLE_CHOICES)
        self.assertEqual(demo_app.style_dd.value, "水彩")

    def test_success_shows_download_buttons(self):
        out_img = _img("blue")
        with patch.object(demo_app.stylize, "stylize", return_value=out_img):
            res = demo_app.generate(_img(), "水彩", "轻量", 0, "", None)
        for idx in (7, 8):
            self.assertIs(res[idx].get("visible"), True)
            path = res[idx].get("value")
            self.assertTrue(Path(path).is_file(), path)
        self.assertIs(res[9].get("visible"), False)
        self.assertEqual(len(list(self.exports.glob("*.jpg"))), 2)

    def test_reset_hides_download_and_retry(self):
        res = demo_app._reset_on_new_image()
        self.assertEqual(len(res), 7)
        for idx in (4, 5, 6):
            self.assertIs(res[idx].get("visible"), False)
        self.assertEqual(res[2], demo_app.STATUS_IDLE)

    def test_export_compare_file(self):
        path = demo_app.export_compare(_img("red", (300, 300)),
                                       _img("blue", (300, 300)),
                                       "水彩", "彻底")
        self.assertIsInstance(path, str)
        file = Path(path)
        self.assertTrue(file.is_file())
        with Image.open(file) as im:
            self.assertLessEqual(max(im.size), demo_app.EXPORT_MAX_EDGE)
            im = im.convert("RGB")
            left = im.getpixel((174, 222))
            right = im.getpixel((498, 222))
        self.assertGreater(left[0], 150)
        self.assertLess(left[2], 120)
        self.assertGreater(right[2], 150)
        self.assertLess(right[0], 120)

    def test_export_compare_missing_returns_update(self):
        self.assertIsInstance(demo_app.export_compare(None, _img()), dict)
        self.assertIsInstance(demo_app.export_compare(_img(), None), dict)

    def test_export_does_not_touch_quota_or_events(self):
        demo_app.export_result(_img(), "水彩")
        demo_app.export_compare(_img(), _img(), "水彩", "轻量")
        self.assertFalse(self.usage.exists())
        self.assertFalse(self.events.exists())


if __name__ == "__main__":
    unittest.main()
