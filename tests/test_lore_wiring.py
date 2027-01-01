"""111 号：梗卡接入创作链（单张 / 组图都吃梗）。零联网：ark_chat 全部 patch。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent import director, promptsmith, researcher, series_director, ui
from agent.brief import validate_brief
from agent.contracts import Brief
from agent.runtime import AgentRuntime


class BriefWithLoreTest(unittest.TestCase):
    def test_zhugeqing_caption(self):
        intent = director.Intent(
            action="create",
            scenario="create",
            goal="被诸葛青打到神志不清，做一张竖图，配上字幕",
            aspect="3:4",
        )
        brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(brief.extra["lore"]["id"], "yiren_zhugeqing")
        self.assertEqual(brief.caption, "平A先手，你拿什么跟我打")
        self.assertIs(brief.wants_text, True)

    def test_no_caption_without_ask(self):
        intent = director.Intent(
            action="create", scenario="create", goal="帮我画一张韩立名震天南的宣传图，16:9"
        )
        brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(brief.extra["lore"]["id"], "fanren_bianjie")
        self.assertEqual(brief.caption, "")

    def test_meme_takes_first_caption(self):
        intent = director.Intent(
            action="create", scenario="meme", goal="灭霸和小浣熊以及扎啤梗，做个梗图"
        )
        brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(brief.extra["lore"]["id"], "meme_mieba_zhapi")
        self.assertEqual(brief.caption, "灭霸的爸爸是灭建国")
        self.assertIs(brief.wants_text, True)

    def test_no_text_hard_clears_caption(self):
        intent = director.Intent(
            action="create",
            scenario="create",
            goal="被诸葛青打到神志不清，做一张竖图，配上字幕",
            hards=("no_text",),
        )
        brief = ui._brief_from_intent(intent, "", mock=True)
        validate_brief(brief)
        self.assertEqual(brief.caption, "")


class PromptsmithLoreTest(unittest.TestCase):
    def lore(self) -> dict:
        return researcher.research("诸葛青 异人之下", mock=True)

    def brief_with_lore(self) -> Brief:
        return Brief(
            goal="被诸葛青打到神志不清",
            scenario="create",
            extra={"raw": "x", "extra_text": "x", "lore": self.lore()},
        )

    def test_rule_compile_gets_lore(self):
        compiled = promptsmith.rule_compile(self.brief_with_lore())
        self.assertIn("梗要点：", compiled.composition)
        # 118 号：措辞改成「画面必须出现（缺一不可）」，且 lore.json 换成可画的 HUD 图标
        self.assertIn("画面必须出现（缺一不可）", compiled.composition)
        self.assertIn("HUD", compiled.composition)

    def test_rule_compile_without_lore_unchanged(self):
        compiled = promptsmith.rule_compile(
            Brief(goal="画一只柯基", scenario="create", extra={"extra_text": "x"})
        )
        self.assertNotIn("梗要点", compiled.composition)
        self.assertNotIn("画面必须出现", compiled.composition)

    def test_user_prompt_gets_lore_line(self):
        text = promptsmith._user_prompt(self.brief_with_lore(), "", "")
        self.assertIn("梗要素卡：《异人之下", text)
        self.assertIn("画面必须出现（缺一不可）", text)


class RuntimeLoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def _runtime(self) -> AgentRuntime:
        return AgentRuntime(
            runs_root=self.tmp / "runs", outputs_dir=self.tmp / "outputs", mock=True
        )

    def _create_brief(self) -> Brief:
        intent = director.Intent(
            action="create",
            scenario="create",
            goal="被诸葛青打到神志不清，做一张竖图，配上字幕",
            aspect="3:4",
        )
        return ui._brief_from_intent(intent, "", mock=True)

    def test_runtime_and_plan_card(self):
        runtime = self._runtime()
        card = runtime.prepare(self._create_brief())
        self.assertIn("诸葛青", card["lore"]["title"])
        self.assertTrue(card["caption"])
        self.assertIn("**我理解的梗**", ui.format_plan(card))

        summary = runtime.run()
        self.assertEqual(summary["status"], "done")
        self.assertEqual(
            [step["kind"] for step in summary["steps"]],
            ["image.create", "caption.draw", "critic", "deliver"],
        )

    def test_series_compile_isolation(self):
        seen: list[dict] = []
        original = promptsmith.compile_prompt

        def spy(ctx, brief, extra="", style_prompt=""):
            seen.append(dict(brief.extra or {}))
            return original(ctx, brief, extra=extra, style_prompt=style_prompt)

        brief = Brief(
            goal="凡人修仙传边界大战",
            scenario="create",
            max_images=2,
            shots=[
                {"title": "封面", "visual": "韩立立于法阵中央"},
                {"title": "对峙", "visual": "银月偷瞄，血罗罩压顶"},
            ],
            extra={
                "raw": "x",
                "extra_text": "x",
                "concept": {"title": "名震天南", "visual": "韩立仰拍"},
                "lore": researcher.research("凡人修仙传 韩立", mock=True),
            },
        )
        with patch("agent.runtime.promptsmith.compile_prompt", side_effect=spy):
            summary = self._runtime().run(brief)

        self.assertEqual(summary["status"], "done")
        self.assertTrue(seen)
        for extra in seen:
            self.assertNotIn("lore", extra)
            self.assertNotIn("concept", extra)
            self.assertIn("extra_text", extra)


class RealModeFallbackTest(unittest.TestCase):
    def test_research_default_caller_none(self):
        # 123 号：web=False 只测「模型凭记忆」这条回退，不出网
        with patch.object(researcher.ark_chat, "call_ark_chat", return_value=None):
            self.assertEqual(researcher.research("今天天气不错", web=False), {})

    def test_research_default_caller_json(self):
        payload = json.dumps({"title": "某新梗", "gist": "解释"}, ensure_ascii=False)
        with patch.object(researcher.ark_chat, "call_ark_chat", return_value=payload):
            card = researcher.research("今天天气不错", web=False)
        self.assertEqual(card["source"], "llm")
        self.assertEqual(card["title"], "某新梗")

    def test_make_shots_default_caller(self):
        with patch.object(series_director.ark_chat, "call_ark_chat", return_value=None):
            shots = series_director.make_shots("今天天气不错", count=2)
        self.assertEqual(len(shots), 2)
        self.assertEqual(shots[0]["title"], "封面")

        payload = json.dumps(
            [
                {"title": "封面甲", "visual": "画面一", "caption": "字一"},
                {"title": "收尾乙", "visual": "画面二", "caption": "字二"},
            ],
            ensure_ascii=False,
        )
        with patch.object(series_director.ark_chat, "call_ark_chat", return_value=payload):
            shots = series_director.make_shots("今天天气不错", count=2)
        self.assertEqual([shot["title"] for shot in shots], ["封面甲", "收尾乙"])


class ChatSeriesLoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def _factory(self, **kwargs):
        return AgentRuntime(
            runs_root=self.tmp / "runs",
            outputs_dir=self.tmp / "outputs",
            mock=kwargs.get("mock", True),
        )

    def test_chat_shows_lore_and_shot_table(self):
        with patch("agent.ui.AgentRuntime", side_effect=self._factory):
            out = ui._on_chat(
                "帮我做一组3张16:9的凡人修仙传边界大战宣传图", [], ui.SCENE_STYLE, True, None, None
            )
        text = "\n".join(str(item.get("content") or "") for item in out[0])
        # 126：计划改成 HTML 卡片（梗块 / 分镜块都有独立 class）
        self.assertIn("ag-plan-lore", text)
        self.assertIn("我理解的梗", text)
        self.assertIn("分镜（3 张）", text)
        self.assertIn("ag-plan-shots", text)


if __name__ == "__main__":
    unittest.main()
