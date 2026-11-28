"""v22 事件调研层测试：零真实 API，unittest 可直接 python 运行。

核心修复：
- ark_chat patcher 同时 mock extract_json (side_effect=json.loads)
- trending 内部 event_research 函数级导入 → patch modules.event_research 本身
- import app（根目录）不是 from modules import app
- researched_at 由 research_event 入口设置（不是空），测试断言要匹配
- confidence 逻辑：有封面→high，无封面+用户→medium，其余→low
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))

import PIL.Image as Image


def _mkimg(w=64, h=64, color="blue"):
    cmap = {"r": "red", "g": "green", "b": "blue", "w": "white",
            "c": "cyan", "cy": "cyan", "o": "orange", "m": "magenta"}
    if color in cmap:
        color = cmap[color]
    return Image.new("RGB", (w, h), color)


def _pil_to_bytes(pil_img):
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG")
    return buf.getvalue()


# ============================================================
# 工具：patch ark_chat 同时 extract_json 设为 json.loads
# ============================================================

def _patch_ark_chat(target):
    """返回 patch 对象 + mock，extract_json 用 json.loads（坏 JSON 返回 None）。"""
    p = mock.patch(target)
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


# ============================================================
# TestEventResearchCore
# ============================================================

class TestEventResearchCore(unittest.TestCase):

    def setUp(self):
        self.p_ark, self.mock_ark = _patch_ark_chat("modules.event_research.ark_chat")

    def tearDown(self):
        self.p_ark.stop()

    def test_understand_cover_success(self):
        from modules import event_research as er
        self.mock_ark.call_ark_chat.return_value = json.dumps({
            "facts_from_cover": ["画面中有一只猫", "背景是厨房"],
            "visual_elements": [
                {"name": "橘猫", "detail": "橙色长毛猫", "source": "user"},
                {"name": "锅", "detail": "黑色铁锅"},
            ],
            "subjects": ["橘猫"],
        })
        result = er.understand_cover(_mkimg(), "热搜", "简介")
        self.assertEqual(result["facts_from_cover"], ["画面中有一只猫", "背景是厨房"])
        for ve in result["visual_elements"]:
            self.assertEqual(ve["source"], "cover")
        self.assertIn("橘猫", result["subjects"])

    def test_understand_cover_ai_empty_or_bad_json(self):
        from modules import event_research as er
        self.mock_ark.call_ark_chat.return_value = None
        r = er.understand_cover(_mkimg(), "t", "d")
        self.assertEqual(r["facts_from_cover"], [])

        self.mock_ark.call_ark_chat.return_value = "not json"
        r2 = er.understand_cover(_mkimg(), "t", "d")
        self.assertEqual(r2, {"facts_from_cover": [], "visual_elements": [], "subjects": []})

    def test_understand_cover_none_pil_no_ai_call(self):
        from modules import event_research as er
        r = er.understand_cover(None, "t")
        self.assertEqual(r["facts_from_cover"], [])
        self.mock_ark.call_ark_chat.assert_not_called()

    def test_infer_from_text_all_inference(self):
        from modules import event_research as er
        self.mock_ark.call_ark_chat.return_value = json.dumps({
            "summary": "某明星疑似隐婚（推断）",
            "subjects": ["明星A"],
            "meme_points": ["隐婚实锤", "狗仔队"],
            "visual_elements": [
                {"name": "八卦杂志封面", "detail": "推测有杂志报道", "source": "cover"},
                {"name": "狗仔相机", "detail": "蹲点偷拍", "source": "inference"},
            ],
        })
        r = er.infer_from_text("某明星隐婚传闻", "抖音热榜")
        self.assertEqual(r["summary"], "某明星疑似隐婚（推断）")
        for ve in r["visual_elements"]:
            self.assertEqual(ve["source"], "inference")

    def test_infer_from_text_ai_empty(self):
        from modules import event_research as er
        self.mock_ark.call_chat = None
        self.mock_ark.call_ark_chat.return_value = None
        r = er.infer_from_text("某标题", "百度热搜")
        self.assertIn("某标题", r["summary"])
        self.assertEqual(r["visual_elements"], [])


# ============================================================
# TestResearchEventFlow
# ============================================================

class TestResearchEventFlow(unittest.TestCase):

    def setUp(self):
        self.p_ark, self.mock_ark = _patch_ark_chat("modules.event_research.ark_chat")
        self.p_req = mock.patch("modules.event_research.requests.get")
        self.p_web = mock.patch("modules.event_research.web_search_enabled", return_value=False)
        self.mock_req = self.p_req.start()
        self.mock_web = self.p_web.start()

    def tearDown(self):
        self.p_ark.stop()
        self.p_req.stop()
        self.p_web.stop()

    def _mock_http_ok(self, img_bytes=None):
        class _R:
            status_code = 200
            content = img_bytes if img_bytes is not None else _pil_to_bytes(_mkimg())
        self.mock_req.return_value = _R()

    def test_有封面_high_confidence(self):
        from modules import event_research as er
        self._mock_http_ok()
        self.mock_ark.call_ark_chat.return_value = json.dumps({
            "facts_from_cover": ["封面有一只橘猫"],
            "visual_elements": [{"name": "橘猫", "detail": "橙色长毛", "source": "cover"}],
            "subjects": ["橘猫"],
        })
        brief = er.research_event(
            title="会做饭的猫", source="B站热榜",
            cover_url="https://i0.hdslb.com/xxx.jpg", desc="desc",
        )
        self.assertEqual(brief["confidence"], "high")
        self.assertIn("封面有一只橘猫", brief["facts_from_cover"])
        self.assertTrue(any(s.startswith("cover:") for s in brief["sources"]))

    def test_无封面纯文本_low_confidence(self):
        from modules import event_research as er
        self.mock_ark.call_ark_chat.return_value = json.dumps({
            "summary": "某明星疑似隐婚（推断）",
            "subjects": ["明星A"],
            "meme_points": ["隐婚实锤"],
            "visual_elements": [{"name": "八卦杂志", "detail": "推测", "source": "cover"}],
        })
        brief = er.research_event(
            title="某明星隐婚传闻", source="抖音热榜", cover_url="",
        )
        self.assertEqual(brief["confidence"], "low")
        for ve in brief["visual_elements"]:
            self.assertEqual(ve["source"], "inference")

    def test_封面下载失败_纯文本归纳_low(self):
        from modules import event_research as er
        class _R:
            status_code = 404
        self.mock_req.return_value = _R()
        self.mock_ark.call_ark_chat.return_value = json.dumps({
            "summary": "某热门事件（推断）",
            "subjects": [], "meme_points": [],
            "visual_elements": [{"name": "X", "detail": "Y", "source": "cover"}],
        })
        brief = er.research_event(
            title="某热门事件", source="B站热榜", cover_url="https://bad.jpg",
        )
        self.assertEqual(brief["confidence"], "low")

    def test_全失败_不抛异常_返回low(self):
        from modules import event_research as er
        self.mock_req.side_effect = Exception("网络挂了")
        self.mock_ark.call_ark_chat.side_effect = Exception("AI 崩了")
        brief = er.research_event(title="X", source="B站热榜", cover_url="http://x.jpg")
        self.assertEqual(brief["confidence"], "low")
        self.assertIsInstance(brief["sources"], list)
        self.assertTrue(len(brief["sources"]) >= 1)
        self.assertIsNot(brief["researched_at"], "")  # 入口设置了

    def test_user_input_priority(self):
        from modules import event_research as er
        self._mock_http_ok()
        call_counter = [0]

        def ark_side(system_prompt="", user_prompt="", extra_user_content=None, **kw):
            call_counter[0] += 1
            if call_counter[0] == 1:
                return json.dumps({
                    "facts_from_cover": ["封面图有汽车"],
                    "visual_elements": [{"name": "汽车", "detail": "红色轿车", "source": "cover"}],
                    "subjects": [],
                })
            else:
                return json.dumps({
                    "facts_from_cover": ["用户截图有彩蛋文字"],
                    "visual_elements": [{"name": "彩蛋文字", "detail": "到此一游", "source": "cover"}],
                    "subjects": [],
                })

        self.mock_ark.call_ark_chat.side_effect = ark_side

        brief = er.research_event(
            title="某事件", source="B站热榜", cover_url="https://x.jpg",
            desc="视频简介",
            user_text="这是我家狗", user_pil=_mkimg(color="green"),
        )
        self.assertIn("这是我家狗", brief["summary"])
        user_elems = [ve for ve in brief["visual_elements"] if ve["source"] == "user"]
        self.assertTrue(len(user_elems) >= 1)
        self.assertTrue(any(s.startswith("user:text") for s in brief["sources"]))
        self.assertTrue(any(s.startswith("user:image") for s in brief["sources"]))

    def test_user_only_medium(self):
        from modules import event_research as er
        brief = er.research_event(
            title="某事件", source="抖音热榜",
            user_text="我知道这个事",
        )
        # 抖音无封面 + 有用户 → medium
        self.assertEqual(brief["confidence"], "medium")


# ============================================================
# TestTrendingFetch
# ============================================================

class TestTrendingFetch(unittest.TestCase):

    def test_b站_含_pic_desc_bvid(self):
        from modules import trending
        with mock.patch.object(trending, "SOURCES", [{
            "name": "B站热榜", "url": "https://x", "headers": {}, "max": 3,
        }]):
            with mock.patch("modules.trending.requests.get") as m_get:
                m_get.return_value = SimpleNamespace(
                    status_code=200,
                    json=lambda: {
                        "data": {"list": [{
                            "title": "热视频", "tname": "娱乐", "owner": {"name": "UP主"},
                            "stat": {"view": 100},
                            "pic": "https://i0.hdslb.com/x.jpg",
                            "desc": "视频简介",
                            "bvid": "BV1xx411c7mu",
                        }]},
                    },
                )
                items = trending._fetch_source(trending.SOURCES[0])
                self.assertEqual(len(items), 1)
                it = items[0]
                self.assertEqual(it["pic"], "https://i0.hdslb.com/x.jpg")
                self.assertEqual(it["desc"], "视频简介")
                self.assertEqual(it["bvid"], "BV1xx411c7mu")
                self.assertEqual(it["source"], "B站热榜")

    def test_抖音_百度_空pic(self):
        from modules import trending
        with mock.patch.object(trending, "SOURCES", [{
            "name": "抖音热榜", "url": "https://x", "headers": {}, "max": 1,
        }]):
            with mock.patch("modules.trending.requests.get") as m_get:
                m_get.return_value = SimpleNamespace(
                    status_code=200,
                    json=lambda: {
                        "data": {"word_list": [{"word": "某热词", "hot_value": 1, "position": 1, "is_n1": False}]},
                    },
                )
                items = trending._fetch_source(trending.SOURCES[0])
                it = items[0]
                self.assertEqual(it["pic"], "")
                self.assertEqual(it["desc"], "")
                self.assertEqual(it["bvid"], "")
                self.assertEqual(it["title"], "某热词")


# ============================================================
# TestAiDeepenWithBrief
# ============================================================

class TestAiDeepenWithBrief(unittest.TestCase):

    def setUp(self):
        # 先 import modules.event_research 让模块加载
        from modules import event_research
        # patch modules.event_research 本身 → ai_deepen_one 内部 import 会拿到 mock
        self.p_er = mock.patch("modules.event_research")
        self.mock_er = self.p_er.start()
        # event_research 模块 mock 需要的方法
        self.mock_er.research_event = mock.MagicMock()
        # 内部 _pil_to_data_url 不会被调到
        # 另外 patch ark_chat.extract_json 在 trending 里
        self.p_tark, self.mock_tark = _patch_ark_chat("modules.trending.ark_chat")
        self.p_local = mock.patch("modules.trending._call_ark_chat_local")
        self.mock_local = self.p_local.start()

    def tearDown(self):
        self.p_er.stop()
        self.p_tark.stop()
        self.p_local.stop()

    def _mk_brief(self, summary="某事件", visuals=None, conf="high"):
        return {
            "summary": summary,
            "subjects": [],
            "meme_points": [],
            "visual_elements": visuals or [
                {"name": "橘猫", "detail": "橙色长毛", "source": "cover"},
            ],
            "facts_from_cover": [], "inferences": [],
            "sources": ["source:B站热榜"],
            "confidence": conf, "researched_at": "2026-01-01T00:00:00",
        }

    def test_deepen_先调研_ai成功(self):
        from modules import trending
        brief = self._mk_brief()
        self.mock_er.research_event.return_value = brief
        self.mock_local.return_value = json.dumps({
            "role": "橘猫厨神",
            "scene": "厨房做饭场景",
            "elements": [{"name": "橘猫", "meaning": "主角", "position": "画面中央"}],
            "style": "日漫", "meme_point": "厨神猫",
            "mood": "搞笑", "composition": "居中", "lighting": "明亮",
        })
        plan, method, got_brief = trending.ai_deepen_one(
            title="一只会做饭的猫", source="B站热榜",
            cover_url="https://x.jpg", desc="desc",
        )
        self.assertEqual(method, "ai")
        self.assertIs(got_brief, brief)
        self.mock_er.research_event.assert_called_once()
        user_text = self.mock_local.call_args.args[0]
        self.assertIn("已知事实", user_text)
        self.assertIn("橘猫", user_text)

    def test_规则兜底_基于brief_不泛化(self):
        from modules import trending
        brief = self._mk_brief(summary="某狗偷饭", visuals=[
            {"name": "大黄狗", "detail": "黄色土狗", "source": "cover"},
            {"name": "饭碗", "detail": "白瓷碗", "source": "cover"},
        ], conf="high")
        self.mock_er.research_event.return_value = brief
        self.mock_local.return_value = None
        plan, method, _ = trending.ai_deepen_one(
            title="大黄狗偷饭", source="抖音热榜",
        )
        self.assertEqual(method, "rule")
        elem_names = [e["name"] for e in plan.get("elements", [])]
        # 规则兜底的 elements 必须来自 brief
        self.assertTrue(any("黄狗" in n or "饭" in n or "碗" in n for n in elem_names), elem_names)
        self.assertFalse(any("热榜" in n for n in elem_names), elem_names)

    def test_预传brief_跳过调研(self):
        from modules import trending
        brief = self._mk_brief()
        self.mock_local.return_value = json.dumps({
            "role": "X", "scene": "Y",
            "elements": [{"name": "E", "meaning": "M", "position": "P"}],
            "style": "日漫", "meme_point": "M", "mood": "", "composition": "", "lighting": "",
        })
        plan, method, got_brief = trending.ai_deepen_one("t", "s", brief=brief)
        self.mock_er.research_event.assert_not_called()
        # ai_deepen_one 内部 dict(brief) 做了浅拷贝 → assertEqual 而非 assertIs
        self.assertEqual(got_brief, brief)


# ============================================================
# TestBuildSchemasBrief
# ============================================================

class TestBuildSchemasBrief(unittest.TestCase):

    def setUp(self):
        self.p_local = mock.patch("modules.trending._call_ark_chat_local", return_value=None)
        self.p_er, _ = _patch_ark_chat("modules.event_research.ark_chat")
        self.mock_local = self.p_local.start()

    def tearDown(self):
        self.p_local.stop()
        self.p_er.stop()

    def test_build_schemas_落调研字段(self):
        from modules import trending
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(trending, "DB_PATH", Path(td) / "meme_db.json"):
                schemes, stats = trending.build_schemas([{
                    "title": "X事件", "source": "B站热榜",
                    "pic": "https://i0.hdslb.com/x.jpg", "desc": "desc", "bvid": "BV1xx",
                    "hot_value": 100,
                }], ai_deepen=False)
        self.assertEqual(len(schemes), 1)
        s = schemes[0]
        self.assertIn("research_brief", s)
        self.assertIn("research_confidence", s)
        self.assertIn("cover_url", s)
        self.assertEqual(s["cover_url"], "https://i0.hdslb.com/x.jpg")

    def test_旧scheme兼容_缺调研字段(self):
        from modules import trending
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "meme_db.json"
            db_path.write_text(json.dumps([{
                "id": "abc123", "event": "旧事件",
                "role": "R", "scene": "S", "elements": [], "style": "日漫",
                "prompt": "p", "source": "B站热榜",
            }], ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(trending, "DB_PATH", db_path):
                schemes = trending.load_db()
                self.assertEqual(len(schemes), 1)
                self.assertIsNone(schemes[0].get("research_brief"))
                self.assertIsNone(schemes[0].get("cover_url"))


# ============================================================
# TestSaveResearchToElements（import app 从根目录）
# ============================================================

class TestSaveResearchToElements(unittest.TestCase):

    def test_save_跳过inference(self):
        import app as app_mod
        brief = {
            "visual_elements": [
                {"name": "橘猫", "detail": "事实", "source": "cover"},
                {"name": "用户补充", "detail": "用户截图", "source": "user"},
                {"name": "推测狗", "detail": "推断", "source": "inference"},
                {"name": "", "detail": "", "source": "cover"},
            ],
        }
        saved = []
        with mock.patch("modules.elements.save_element") as m_save:
            m_save.side_effect = lambda n, **kw: saved.append(n) or None
            with mock.patch.object(app_mod, "_get_scheme") as m_get:
                m_get.return_value = {"id": "x", "research_brief": brief}
                r = app_mod._save_research_to_elements("x")
        self.assertIn("橘猫", saved)
        self.assertIn("用户补充", saved)
        self.assertNotIn("推测狗", saved)
        self.assertEqual(len(saved), 2)
        self.assertIn("已入库", r)

    def test_no_brief(self):
        import app as app_mod
        with mock.patch.object(app_mod, "_get_scheme") as m_get:
            m_get.return_value = {"id": "x"}
            r = app_mod._save_research_to_elements("x")
        self.assertIn("暂无调研档案", r)


# ============================================================
# TestFormatBriefText
# ============================================================

class TestFormatBriefText(unittest.TestCase):

    def test_format_full(self):
        import app as app_mod
        brief = {
            "confidence": "high",
            "researched_at": "2026-11-28T10:00:00",
            "sources": ["source:B站热榜", "cover:https://x.jpg"],
            "summary": "某事件经过",
            "subjects": ["橘猫", "厨师"],
            "meme_points": ["厨神猫"],
            "visual_elements": [
                {"name": "橘猫", "detail": "橙色长毛", "source": "cover"},
            ],
            "facts_from_cover": ["有猫"],
            "inferences": [],
        }
        text = app_mod._format_brief_text(brief)
        self.assertIn("high", text)
        self.assertIn("某事件经过", text)
        self.assertIn("橘猫", text)
        self.assertIn("cover", text)

    def test_format_none(self):
        import app as app_mod
        self.assertIn("暂无调研", app_mod._format_brief_text(None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
