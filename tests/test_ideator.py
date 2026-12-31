"""100 号：创意路线闸门（route / 概念自检）+ 读图画像（scout）——全部离线。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from agent import ideator, scout


class NormalizeConceptTest(unittest.TestCase):
    def test_keys_always_complete(self):
        out = ideator.normalize_concept({"route": "aesthetic", "title": "雨夜", "hook": "等单"})
        self.assertEqual(
            set(out),
            {"route", "title", "hook", "visual", "meme_source", "swap_hint", "tone"},
        )

    def test_unknown_route_falls_back_aesthetic(self):
        out = ideator.normalize_concept({"route": "poster", "title": "霓虹", "hook": "加班"})
        self.assertEqual(out["route"], "aesthetic")
        self.assertEqual(out["meme_source"], "none")

    def test_swap_clears_fields_and_default_hint(self):
        out = ideator.normalize_concept(
            {"route": "swap", "title": "不该有", "hook": "不该有", "visual": "不该有"}
        )
        self.assertEqual(out["route"], "swap")
        self.assertEqual((out["title"], out["hook"], out["visual"]), ("", "", ""))
        self.assertEqual(out["meme_source"], "none")
        self.assertEqual(out["swap_hint"], ideator.DEFAULT_SWAP_HINT)

        kept = ideator.normalize_concept({"route": "swap", "swap_hint": "换一张有表情的"})
        self.assertEqual(kept["swap_hint"], "换一张有表情的")

    def test_aesthetic_forces_none_and_empty_returns_empty(self):
        out = ideator.normalize_concept(
            {"route": "aesthetic", "title": "海边", "hook": "风", "meme_source": "hotspot"}
        )
        self.assertEqual(out["meme_source"], "none")
        self.assertEqual(out["swap_hint"], "")
        self.assertEqual(ideator.normalize_concept({"route": "aesthetic"}), {})

    def test_meme_source_normalized(self):
        out = ideator.normalize_concept({"route": "meme", "title": "短腿", "hook": "跑不动"})
        self.assertEqual(out["route"], "meme")
        self.assertEqual(out["meme_source"], "subject")

        out = ideator.normalize_concept(
            {"route": "meme", "title": "短腿", "hook": "跑不动", "meme_source": "hotspot"}
        )
        self.assertEqual(out["meme_source"], "hotspot")

    def test_meme_without_title_or_hook_degrades(self):
        self.assertEqual(
            ideator.normalize_concept({"route": "meme", "meme_source": "subject"}), {}
        )


class BuildUserPromptTest(unittest.TestCase):
    def setUp(self):
        self.subject = {
            "subject": "一只柯基，坐姿正面",
            "traits": ["短腿", "大耳朵"],
            "vibe": "日常正经",
            "meme_potential": "low",
            "aesthetic_potential": "high",
            "why": "主体太端正",
        }

    def test_subject_card_and_values(self):
        text = ideator.build_user_prompt("做张海报", subject=self.subject, style="赛博朋克")
        self.assertIn("画面要素卡", text)
        self.assertIn("短腿", text)
        self.assertIn("大耳朵", text)
        self.assertIn("日常正经", text)
        self.assertIn("low", text)
        self.assertIn("high", text)

    def test_subject_missing_conservative(self):
        text = ideator.build_user_prompt("做张海报", subject=None)
        self.assertIn("未提供", text)
        self.assertIn("aesthetic", text)

    def test_wants_meme_hotspot_and_issues(self):
        text = ideator.build_user_prompt(
            "给这只狗做张有梗的图",
            wants_meme=True,
            hotspot={"event": "周一早八", "meme_point": "电量只剩 1%"},
            issues=["道具堆砌", "梗说不清"],
        )
        self.assertIn("用户是否点名要梗：是", text)
        self.assertIn("可借力的热梗", text)
        self.assertIn("周一早八", text)
        self.assertIn("电量只剩 1%", text)
        self.assertIn("上一版被指出的问题", text)
        self.assertIn("道具堆砌", text)

    def test_prev_still_included(self):
        text = ideator.build_user_prompt(
            "再改一版", prev={"title": "机械打工犬", "hook": "旧梗"}
        )
        self.assertIn("上一版创意", text)
        self.assertIn("机械打工犬", text)


class ConceptSystemTest(unittest.TestCase):
    def test_system_mentions_routes_and_budget(self):
        system = ideator.CONCEPT_SYSTEM
        for word in ("aesthetic", "meme", "swap", "堆砌", "最多 2 个", "swap_hint"):
            self.assertIn(word, system, word)
        self.assertIn("主体普通正经", system)


class MakeConceptTest(unittest.TestCase):
    def test_valid_json_returns_six_keys(self):
        answer = json.dumps(
            {"route": "meme", "title": "短腿冲刺", "hook": "腿短但心大", "visual": "赛道"}
        )
        mock = type("M", (), {})()
        calls = []

        def fake(system, user, think=False):
            calls.append(think)
            return answer

        out = ideator.make_concept("做个梗图", chat_fn=fake)
        self.assertEqual(out["route"], "meme")
        self.assertEqual(
            set(out),
            {"route", "title", "hook", "visual", "meme_source", "swap_hint", "tone"},
        )
        self.assertEqual(out["meme_source"], "subject")
        self.assertEqual(calls, [True])
        self.assertIsNotNone(mock)

    def test_bad_answers_return_empty(self):
        self.assertEqual(ideator.make_concept("x", chat_fn=lambda s, u: "乱七八糟"), {})
        self.assertEqual(ideator.make_concept("x", chat_fn=lambda s, u: "【MOCK】{}"), {})

        def boom(system, user, think=False):
            raise RuntimeError("网络超时")

        self.assertEqual(ideator.make_concept("x", chat_fn=boom), {})

    def test_mock_short_circuits_without_calling(self):
        calls = []

        def fake(system, user, think=False):
            calls.append(1)
            return "{}"

        self.assertEqual(ideator.make_concept("x", chat_fn=fake, mock=True), {})
        self.assertEqual(calls, [])

    def test_swap_concept_has_default_hint(self):
        out = ideator.make_concept(
            "给这只柯基做赛博梗图", chat_fn=lambda s, u: '{"route":"swap"}'
        )
        self.assertEqual(out["route"], "swap")
        self.assertTrue(out["swap_hint"])


class ReviewConceptTest(unittest.TestCase):
    def test_score_and_issues(self):
        fake = lambda s, u: '{"score": 2, "issues": ["道具堆砌", "梗说不清"]}'
        self.assertEqual(
            ideator.review_concept({"route": "meme"}, chat_fn=fake),
            (2, ["道具堆砌", "梗说不清"]),
        )

    def test_score_clamped(self):
        self.assertEqual(ideator.review_concept({}, chat_fn=lambda s, u: "{}"), (5, []))
        self.assertEqual(
            ideator.review_concept({"route": "meme"}, chat_fn=lambda s, u: '{"score": 9}'),
            (5, []),
        )
        self.assertEqual(
            ideator.review_concept({"route": "meme"}, chat_fn=lambda s, u: '{"score": -3}'),
            (1, []),
        )

    def test_bad_outputs_do_not_block(self):
        self.assertEqual(ideator.review_concept({"route": "meme"}, chat_fn=lambda s, u: "乱码"), (5, []))
        self.assertEqual(ideator.review_concept({"route": "meme"}, chat_fn=lambda s, u: "【MOCK】"), (5, []))
        self.assertEqual(ideator.review_concept({}, chat_fn=lambda s, u: '{"score": 1}'), (5, []))

        def boom(system, user, think=False):
            raise RuntimeError("x")

        self.assertEqual(ideator.review_concept({"route": "meme"}, chat_fn=boom), (5, []))

    def test_mock_and_empty_concept(self):
        calls = []
        fake = lambda s, u: calls.append(1) or '{"score": 1}'
        self.assertEqual(ideator.review_concept({"route": "meme"}, chat_fn=fake, mock=True), (5, []))
        self.assertEqual(calls, [])


class ScoutTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.image = Path(self._tmp.name) / "sample.jpg"
        Image.new("RGB", (64, 48), (120, 160, 200)).save(self.image, format="JPEG")

    def test_normalize_subject_defaults_and_limits(self):
        out = scout.normalize_subject(
            {
                "subject": "一只柯基",
                "traits": ["短腿", "大耳朵", "屁股圆", "毛亮", "多余"],
                "vibe": "日常正经",
                "meme_potential": "极高",
                "aesthetic_potential": "high",
                "why": "太端正",
            }
        )
        self.assertEqual(out["meme_potential"], "mid")
        self.assertEqual(len(out["traits"]), 4)
        self.assertEqual(out["aesthetic_potential"], "high")

        self.assertEqual(scout.normalize_subject({}), {})
        self.assertEqual(scout.normalize_subject("乱码"), {})

    def test_read_subject_with_fake_vision(self):
        answer = json.dumps(
            {
                "subject": "一只柯基，坐姿正面",
                "traits": ["短腿"],
                "vibe": "日常正经",
                "meme_potential": "low",
                "aesthetic_potential": "high",
                "why": "太端正",
            }
        )
        seen = {}

        def fake_vision(system, user, data_url):
            seen["system"] = system
            seen["url"] = data_url[:30]
            return answer

        out = scout.read_subject(self.image, vision_fn=fake_vision)
        self.assertEqual(out["subject"], "一只柯基，坐姿正面")
        self.assertEqual(out["meme_potential"], "low")
        self.assertTrue(seen["url"].startswith("data:image/jpeg;base64,"))

    def test_read_subject_safe_on_failures(self):
        self.assertEqual(scout.read_subject(self.image, vision_fn=lambda s, u, d: "乱码"), {})
        self.assertEqual(scout.read_subject(self.image, vision_fn=lambda s, u, d: "【MOCK】{}"), {})
        self.assertEqual(scout.read_subject(self.image, vision_fn=lambda s, u, d: ""), {})
        self.assertEqual(
            scout.read_subject(self.image, vision_fn=lambda s, u, d: 1 / 0), {}
        )
        self.assertEqual(scout.read_subject(Path(self._tmp.name) / "nope.jpg"), {})

    def test_mock_short_circuits_without_calling(self):
        calls = []
        fake = lambda s, u, d: calls.append(1) or "{}"
        self.assertEqual(scout.read_subject(self.image, vision_fn=fake, mock=True), {})
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
