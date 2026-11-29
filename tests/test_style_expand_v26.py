"""v26 风格智能扩写 + 启动静默抓取测试。零真实 API / 零真实网络。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))

from modules import style_lab


def _patch_ark():
    """patch style_lab.ark_chat：call_ark_chat 固定、extract_json 真实解析。"""
    p = mock.patch.object(style_lab, "ark_chat")
    m = p.start()

    def _extract(s):
        if not isinstance(s, str):
            return s
        try:
            return json.loads(s)
        except Exception:
            return None

    m.extract_json.side_effect = _extract
    return p, m


_GOOD = {
    "description": "冷调高级赛博霓虹风",
    "features": {
        "color": ["蓝紫主色", "霓虹粉点缀"],
        "lighting": ["冷调环境光", "霓虹边缘光"],
        "line_brush": ["硬朗直线"],
        "material": ["金属质感", "玻璃反射"],
        "rendering": ["高对比渲染"],
        "composition": ["低角度广角"],
        "mood": ["冷峻未来感"],
    },
    "style_prompt": (
        "整体以冷蓝紫为主色的未来都市赛博风，霓虹粉紫边缘光勾勒轮廓，"
        "金属与玻璃材质强反射，高对比硬核渲染，硬朗直线构成，低角度广角构图，"
        "冷峻克制的未来感氛围，画面干净利落、层次分明。"
    ),
}


class TestExpandStyleFromText(unittest.TestCase):

    def setUp(self):
        self.p, self.mock_ark = _patch_ark()

    def tearDown(self):
        self.p.stop()

    def test_success(self):
        self.mock_ark.call_ark_chat.return_value = json.dumps(_GOOD, ensure_ascii=False)
        result = style_lab.expand_style_from_text("想要冷冷的、高级一点的赛博风", "偏蓝紫")
        self.assertEqual(set(result.keys()), {"description", "features", "style_prompt"})
        self.assertEqual(result["description"], _GOOD["description"])
        self.assertIn("赛博", result["style_prompt"])
        # 七维度齐全
        self.assertEqual(len(result["features"]), 7)
        for k in ("color", "lighting", "line_brush", "material", "rendering", "composition", "mood"):
            self.assertIn(k, result["features"])
            self.assertIsInstance(result["features"][k], list)
        # 确为纯文本调用（不传多模态图片）
        kwargs = self.mock_ark.call_ark_chat.call_args.kwargs
        self.assertNotIn("extra_user_content", kwargs)

    def test_features_missing_dims_filled(self):
        partial = {"description": "x", "features": {"color": ["红"]}, "style_prompt": "一段风格描述"}
        self.mock_ark.call_ark_chat.return_value = json.dumps(partial, ensure_ascii=False)
        result = style_lab.expand_style_from_text("红色系")
        self.assertEqual(result["features"]["color"], ["红"])
        self.assertEqual(result["features"]["mood"], [])
        self.assertEqual(len(result["features"]), 7)

    def test_empty_brief_raises(self):
        for bad in ("", "   ", None):
            with self.assertRaises(style_lab.StyleLabError):
                style_lab.expand_style_from_text(bad if bad is not None else "")
        self.mock_ark.call_ark_chat.assert_not_called()

    def test_ark_returns_none_raises(self):
        self.mock_ark.call_ark_chat.return_value = None
        with self.assertRaises(style_lab.StyleLabError):
            style_lab.expand_style_from_text("随便")

    def test_bad_json_raises(self):
        self.mock_ark.call_ark_chat.return_value = "这不是 JSON"
        with self.assertRaises(style_lab.StyleLabError):
            style_lab.expand_style_from_text("随便")

    def test_empty_style_prompt_raises(self):
        self.mock_ark.call_ark_chat.return_value = json.dumps(
            {"description": "x", "features": {}, "style_prompt": "   "}, ensure_ascii=False
        )
        with self.assertRaises(style_lab.StyleLabError):
            style_lab.expand_style_from_text("随便")

    def test_does_not_write_profile(self):
        """只出预览：不建目录、不落库、不调用 create_style_manual。"""
        self.mock_ark.call_ark_chat.return_value = json.dumps(_GOOD, ensure_ascii=False)
        tmp = Path(tempfile.mkdtemp())
        with mock.patch.object(style_lab, "LIB_DIR", tmp / "lib"), \
             mock.patch.object(style_lab, "BUILTIN_DIR", tmp / "lib" / "_builtin"), \
             mock.patch.object(style_lab, "CUSTOM_DIR", tmp / "lib" / "_custom"), \
             mock.patch.object(style_lab, "create_style_manual") as m_create:
            result = style_lab.expand_style_from_text("赛博风")
            m_create.assert_not_called()
            self.assertTrue(result["style_prompt"])
            self.assertFalse((tmp / "lib").exists())  # 未创建任何目录


class TestSilentFetch(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        import gradio as gr
        gr.Blocks.launch = lambda *a, **k: None
        import app as app_module
        cls.app = app_module

    def test_refresh_when_needed(self):
        with mock.patch.object(self.app.trending, "needs_daily_refresh", return_value=True) as m_need, \
             mock.patch.object(self.app.trending, "fetch_and_update") as m_fetch:
            self.app._silent_fetch()
        m_need.assert_called_once()
        m_fetch.assert_called_once_with(ai_deepen=False)

    def test_skip_when_already_refreshed(self):
        with mock.patch.object(self.app.trending, "needs_daily_refresh", return_value=False), \
             mock.patch.object(self.app.trending, "fetch_and_update") as m_fetch:
            self.app._silent_fetch()
        m_fetch.assert_not_called()

    def test_exception_swallowed(self):
        with mock.patch.object(self.app.trending, "needs_daily_refresh", side_effect=RuntimeError("boom")):
            self.app._silent_fetch()  # 不抛

    def test_fetch_exception_swallowed(self):
        with mock.patch.object(self.app.trending, "needs_daily_refresh", return_value=True), \
             mock.patch.object(self.app.trending, "fetch_and_update", side_effect=RuntimeError("boom")):
            self.app._silent_fetch()  # 不抛
        self.assertTrue(True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
