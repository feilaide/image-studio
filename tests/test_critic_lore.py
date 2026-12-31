"""112 号：critic 审梗口径（单张看梗落地、组图按本张分镜评）。零联网。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from agent import critic, director, researcher, ui
from agent.contracts import Brief
from agent.critic import CriticVerdict
from agent.runtime import AgentRuntime

LORE = researcher.research("诸葛青 异人之下", mock=True)
CONCEPT = {"title": "名震天南", "hook": "被平A先手打到神志不清", "visual": "韩立仰拍立于法阵"}


def make_image(path: Path) -> Path:
    rng = np.random.default_rng(4)
    data = rng.integers(0, 256, (256, 256, 3), dtype=np.uint8)
    Image.fromarray(data, "RGB").save(path)
    return path


class PromptLoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.image = make_image(Path(self._tmp.name) / "img.png")

    def user_prompt(self, brief: Brief) -> str:
        _, user, _ = critic.build_review_messages(brief, self.image)
        return user

    def test_single_with_lore(self):
        brief = Brief(goal="被诸葛青打到神志不清", scenario="create", extra={"lore": LORE})
        user = self.user_prompt(brief)
        self.assertIn("梗要素卡：《异人之下", user)
        # 118 号：lore.json 的 visual_symbols 改成可画形态（含 HUD 技能图标）
        self.assertIn("画面要有：", user)
        self.assertIn("HUD", user)
        self.assertIn("梗落地口径", user)
        self.assertIn("intent 只能给 1~2 分", user)
        self.assertIn("一半以上才算落地", user)
        self.assertNotIn("组图评审口径", user)
        self.assertNotIn("本张是组图", user)

    def test_without_lore_unchanged(self):
        brief = Brief(goal="把这张图改成水彩", scenario="style")
        user = self.user_prompt(brief)
        self.assertNotIn("梗要素卡", user)
        self.assertNotIn("梗落地口径", user)
        self.assertNotIn("组图评审口径", user)

    def test_shot_with_lore(self):
        brief = Brief(
            goal="凡人边界大战",
            scenario="create",
            caption="这个二五仔",
            extra={
                "lore": researcher.research("凡人修仙传 韩立", mock=True),
                "shot": {
                    "index": 2,
                    "total": 3,
                    "title": "展开",
                    "visual": "银月偷瞄，血罗罩压顶",
                },
            },
        )
        user = self.user_prompt(brief)
        self.assertIn("本张是组图中的第 2/3 张", user)
        self.assertIn("展开", user)
        self.assertIn("银月偷瞄", user)
        self.assertIn("组图评审口径", user)
        self.assertIn("梗落地口径（组图）", user)
        self.assertNotIn("一半以上才算落地", user)
        self.assertIn("后期字幕", user)

    def test_shot_without_lore(self):
        brief = Brief(
            goal="画一组赛博柯基",
            scenario="create",
            extra={"shot": {"index": 1, "total": 3, "title": "封面", "visual": "柯基立于霓虹下"}},
        )
        user = self.user_prompt(brief)
        self.assertIn("本张是组图中的第 1/3 张", user)
        self.assertIn("组图评审口径", user)
        self.assertNotIn("梗落地口径", user)

    def test_defensive_helpers(self):
        self.assertEqual(critic._lore(Brief(goal="x", extra=None)), {})
        self.assertEqual(critic._lore(Brief(goal="x", extra={"lore": "坏数据"})), {})
        self.assertEqual(critic._shot(Brief(goal="x", extra={"shot": ["不是dict"]})), {})
        self.assertEqual(critic._shot(Brief(goal="x", extra={"shot": {"index": "x"}})), {})

        for brief in (
            Brief(goal="x", extra=None),
            Brief(goal="x", extra={"lore": "坏数据"}),
            Brief(goal="x", extra={"shot": ["不是dict"]}),
        ):
            system, user, extra = critic.build_review_messages(brief, self.image)
            self.assertTrue(system)
            self.assertTrue(user)
            self.assertTrue(extra)


class SeriesReviewTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.image = make_image(self.tmp / "src.png")

    def make_brief(self) -> Brief:
        return Brief(
            goal="凡人修仙传边界大战宣传组图",
            scenario="create",
            inputs=[str(self.image)],
            max_images=2,
            budget_cny=1.0,
            max_seconds=300,
            shots=[
                {"title": "封面", "visual": "韩立立于法阵中央", "caption": "名震天南"},
                {"title": "对峙", "visual": "银月偷瞄，血罗罩压顶", "caption": "这个二五仔"},
            ],
            extra={
                "raw": "x",
                "extra_text": "x",
                "concept": dict(CONCEPT),
                "lore": researcher.research("凡人修仙传 韩立", mock=True),
            },
        )

    def runtime(self, reviewer) -> AgentRuntime:
        return AgentRuntime(
            runs_root=self.tmp / "runs",
            outputs_dir=self.tmp / "outputs",
            mock=True,
            reviewer=reviewer,
        )

    def test_each_shot_reviewed_with_own_brief(self):
        seen: list[dict] = []

        def fake(image_path, brief):
            seen.append(
                {
                    "shot": dict((brief.extra or {}).get("shot") or {}),
                    "caption": brief.caption,
                    "caption_style": brief.caption_style,
                    "goal": brief.goal,
                    "extra_keys": set((brief.extra or {}).keys()),
                    "has_lore": bool((brief.extra or {}).get("lore")),
                }
            )
            return CriticVerdict(passed=True, score=4.5, method="vlm")

        runtime = self.runtime(fake)
        summary = runtime.run(self.make_brief())

        self.assertEqual(summary["status"], "done")
        self.assertEqual(len(seen), 2)
        self.assertEqual([row["shot"]["index"] for row in seen], [1, 2])
        self.assertTrue(all(row["shot"]["total"] == 2 for row in seen))
        self.assertEqual([row["caption"] for row in seen], ["名震天南", "这个二五仔"])
        self.assertEqual(seen[0]["caption_style"], "subtitle")
        self.assertIn("本张分镜", seen[0]["goal"])
        for row in seen:
            self.assertNotIn("concept", row["extra_keys"])
            self.assertTrue(row["has_lore"])

    def test_original_brief_untouched(self):
        runtime = self.runtime(lambda path, brief: CriticVerdict(passed=True, score=4.0))
        runtime.run(self.make_brief())

        self.assertEqual(runtime.brief.caption, "")
        self.assertIn("concept", runtime.brief.extra)
        self.assertNotIn("shot", runtime.brief.extra)

    def test_one_shot_failure_isolated(self):
        calls = {"n": 0}

        def fake(image_path, brief):
            calls["n"] += 1
            if calls["n"] == 2:
                return CriticVerdict(passed=False, score=2.0, method="vlm")
            return CriticVerdict(passed=True, score=4.5, method="vlm")

        runtime = self.runtime(fake)
        summary = runtime.run(self.make_brief())

        self.assertEqual([row["passed"] for row in summary["shots"]], [True, False])
        self.assertEqual(len(summary["finals"]), 2)


class SinglePathUnchangedTest(unittest.TestCase):
    def test_brief_from_intent_carries_lore(self):
        intent = director.Intent(
            action="create", scenario="create", goal="被诸葛青打到神志不清，做一张竖图"
        )
        brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(brief.extra["lore"]["id"], "yiren_zhugeqing")


class CriticChecklistTest(unittest.TestCase):
    """119 号：must_include 逐项核对 + 字幕一致性。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.image = make_image(Path(self._tmp.name) / "img.png")

    def user_prompt(self, brief: Brief) -> str:
        _, user, _ = critic.build_review_messages(brief, self.image)
        return user

    def test_must_include_checklist(self):
        brief = Brief(goal="被诸葛青打到神志不清", scenario="create", extra={"lore": LORE})
        user = self.user_prompt(brief)
        self.assertIn("逐项核对", user)
        self.assertIn("缺：", user)
        self.assertIn("intent 最多 3 分", user)

    def test_checklist_absent_without_lore(self):
        user = self.user_prompt(Brief(goal="画一只柯基", scenario="create"))
        self.assertNotIn("逐项核对", user)
        self.assertNotIn("缺：", user)

    def test_caption_consistency(self):
        brief = Brief(
            goal="灭霸校园梗", scenario="meme", caption="灭霸的爸爸是灭建国"
        )
        user = self.user_prompt(brief)
        self.assertIn("字幕一致性", user)
        self.assertIn("字幕与画面错位", user)
        self.assertIn("intent 最多 2 分", user)

    def test_caption_absent_when_empty(self):
        user = self.user_prompt(Brief(goal="画一只柯基", scenario="create"))
        self.assertNotIn("字幕一致性", user)
        self.assertNotIn("字幕与画面错位", user)

    def test_shot_caption_counts(self):
        brief = Brief(
            goal="凡人边界大战",
            scenario="create",
            extra={"shot": {"index": 2, "total": 3, "title": "展开", "visual": "银月偷瞄", "caption": "这个二五仔"}},
        )
        user = self.user_prompt(brief)
        self.assertIn("字幕一致性", user)
        self.assertIn("这个二五仔", user)
        # hard_fails 规则未变：仍只认硬要求枚举项
        self.assertIn("硬失败规则", user)
        self.assertIn("element_complete", user)


if __name__ == "__main__":
    unittest.main()
