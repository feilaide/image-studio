"""110 号：套图导演 + 对话接线（组图张数 → Brief.shots → 计划卡分镜表）。零联网。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from agent import director, researcher, series_director, ui
from agent.brief import validate_brief
from agent.contracts import Brief
from agent.planner import plan
from agent.runtime import AgentRuntime


class DetectShotsTest(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(series_director.detect_shots("做一组图"), 3)
        self.assertEqual(series_director.detect_shots("做3张"), 3)
        self.assertEqual(series_director.detect_shots("来个四张组图"), 4)
        self.assertEqual(series_director.detect_shots("两张"), 2)
        self.assertEqual(series_director.detect_shots("做一张图"), 0)
        self.assertEqual(series_director.detect_shots("画个海报"), 0)


class MakeShotsTest(unittest.TestCase):
    GOAL = "凡人修仙传边界大战，韩立名震天南，银月可爱"

    def test_rule_shots(self):
        shots = series_director.make_shots(self.GOAL, count=3, mock=True)
        self.assertEqual(len(shots), 3)
        self.assertEqual(shots[0]["title"], "封面")
        for shot in shots:
            self.assertTrue(shot["visual"])
            self.assertTrue(shot["caption"])
            self.assertLessEqual(len(shot["caption"]), 14)

        brief = Brief(goal=self.GOAL, scenario="create", shots=shots, max_images=3)
        validate_brief(brief)

    def test_rule_shots_caption_style(self):
        # 120 号：封面走 poster 大字，其余 subtitle
        shots = series_director.make_shots(self.GOAL, count=3, mock=True)
        self.assertEqual(shots[0]["caption_style"], "poster")
        self.assertEqual([shot["caption_style"] for shot in shots[1:]], ["subtitle", "subtitle"])

        cleaned = series_director._clean_shots(
            [
                {"title": "封面", "visual": "画面一", "caption_style": "huge"},
                {"title": "展开", "visual": "画面二", "caption_style": "Poster"},
            ],
            count=2,
        )
        self.assertEqual(cleaned[0]["caption_style"], "")
        self.assertEqual(cleaned[1]["caption_style"], "poster")

    def test_lore_card_makes_it_concrete(self):
        card = researcher.research("灭霸 小浣熊 扎啤", mock=True)
        shots = series_director.make_shots(
            "灭霸和小浣熊以及扎啤梗", count=3, lore=card, mock=True
        )
        captions = " / ".join(shot["caption"] for shot in shots)
        visuals = " / ".join(shot["visual"] for shot in shots)
        self.assertTrue("灭霸的爸爸是灭建国" in captions or "被艾特的都是扎啤" in captions)
        self.assertTrue("扎啤杯" in visuals or "小浣熊" in visuals)

    def test_count_clamp_and_fourth(self):
        self.assertEqual(len(series_director.make_shots(self.GOAL, count=1, mock=True)), 2)
        four = series_director.make_shots(self.GOAL, count=4, mock=True)
        self.assertEqual(len(four), 4)
        self.assertEqual(four[3]["title"], "收尾")

    def test_llm_path(self):
        payload = json.dumps(
            [
                {"title": "封面", "visual": "仰拍韩立立于法阵中央", "caption": "名震天南"},
                {"title": "对峙", "visual": "银月偷瞄，血罗罩压顶", "caption": "这个二五仔"},
                {"title": "收尾", "visual": "天南修士列阵远景", "caption": "稳了"},
            ],
            ensure_ascii=False,
        )
        shots = series_director.make_shots(
            self.GOAL, count=3, chat_fn=lambda system, user: f"```json\n{payload}\n```"
        )
        self.assertEqual([shot["title"] for shot in shots], ["封面", "对峙", "收尾"])

    def test_llm_garbage_falls_back(self):
        fallback = series_director.make_shots(
            self.GOAL, count=3, chat_fn=lambda system, user: "不是 JSON"
        )
        self.assertEqual(len(fallback), 3)
        self.assertEqual(fallback[0]["title"], "封面")

        def boom(system, user):
            raise RuntimeError("超时")

        self.assertEqual(len(series_director.make_shots(self.GOAL, count=2, chat_fn=boom)), 2)


class DirectorShotsTest(unittest.TestCase):
    TEXT = "帮我做一组3张16:9的凡人修仙传边界大战宣传图"

    def test_rules(self):
        intent = director.intent_from_rules(self.TEXT, has_input=False)
        self.assertEqual(intent.scenario, "create")
        self.assertEqual(intent.shots, 3)
        self.assertEqual(intent.aspect, "16:9")
        self.assertEqual(intent.to_dict()["shots"], 3)

    def test_json(self):
        intent = director.intent_from_json(
            {"action": "create", "scenario": "create", "shots": 3}, self.TEXT, has_input=False
        )
        self.assertEqual(intent.shots, 3)

    def test_no_series_hint(self):
        intent = director.intent_from_rules("把这张图改成水彩", has_input=True)
        self.assertEqual(intent.shots, 0)


class BriefAndCardTest(unittest.TestCase):
    def test_brief_gets_shots(self):
        intent = director.Intent(
            action="create",
            scenario="create",
            goal="凡人修仙传边界大战宣传组图",
            shots=3,
            aspect="16:9",
        )
        brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(len(brief.shots), 3)
        self.assertGreaterEqual(brief.max_images, 3)

        result = plan(validate_brief(brief))
        self.assertEqual(result.steps[0].kind, "series.render")

    def test_no_shots_keeps_empty(self):
        intent = director.Intent(action="create", scenario="create", goal="画一张海报")
        brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(brief.shots, [])
        self.assertNotEqual(plan(validate_brief(brief)).steps[0].kind, "series.render")

    def test_plan_card_shots_have_visual(self):
        intent = director.Intent(
            action="create", scenario="create", goal="凡人修仙传边界大战宣传组图", shots=2
        )
        brief = ui._brief_from_intent(intent, "", mock=True)
        with tempfile.TemporaryDirectory() as tmp:
            runtime = AgentRuntime(
                runs_root=Path(tmp) / "runs", outputs_dir=Path(tmp) / "out", mock=True
            )
            card = runtime.prepare(brief)
        self.assertEqual(len(card["shots"]), 2)
        self.assertTrue(card["shots"][0]["visual"])


class ChatSeriesTest(unittest.TestCase):
    TEXT = "帮我做一组3张16:9的凡人修仙传边界大战宣传图"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.image = self.tmp / "src.png"
        Image.new("RGB", (64, 64), (90, 120, 150)).save(self.image)

    def _factory(self, **kwargs):
        return AgentRuntime(
            runs_root=self.tmp / "runs",
            outputs_dir=self.tmp / "outputs",
            mock=kwargs.get("mock", True),
        )

    @staticmethod
    def _text(messages):
        return "\n".join(str(item.get("content") or "") for item in messages)

    def test_on_chat_renders_shot_table(self):
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat(self.TEXT, [], "风格化", True, None, None)

        text = self._text(out[0])
        # 126：分镜从 Markdown 表格 / 有序列表改成卡片里的 ag-plan-shots
        self.assertIn("分镜（3 张）", text)
        self.assertIn("ag-plan-shots", text)
        self.assertIn("<b>封面</b>", text)
        self.assertTrue(out[4].get("session"))

    def test_single_image_flow_unchanged(self):
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat("把这张图改成水彩", [], "风格化", True, str(self.image), None)

        text = self._text(out[0])
        self.assertNotIn("**分镜", text)
        self.assertIn("我打算这么干", text)


if __name__ == "__main__":
    unittest.main()
