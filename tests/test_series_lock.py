"""117 号：组图画幅统一（默认 3:4 / 整组同一 size）+ 整组风格锁 style_lock。零联网。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from agent import auto, director, series_director, ui
from agent.brief import resolved_size
from agent.contracts import Brief
from agent.runtime import AgentRuntime


def fake_image(size=(64, 64)) -> Image.Image:
    rng = np.random.default_rng(7)
    data = rng.integers(0, 256, (size[1], size[0], 3), dtype=np.uint8)
    return Image.fromarray(data, "RGB")


class SeriesAspectTest(unittest.TestCase):
    def test_group_defaults_to_3_4(self):
        intent = director.Intent(
            action="create",
            scenario="create",
            goal="灭霸和小浣熊以及扎啤梗挺火的，做一组梗图",
            shots=3,
        )
        brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(len(brief.shots), 3)
        self.assertEqual(brief.aspect, "3:4")
        self.assertEqual(resolved_size(brief), "1728x2304")

    def test_single_keeps_empty_aspect(self):
        intent = director.Intent(action="create", scenario="create", goal="画一只猫")
        brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(brief.shots, [])
        self.assertEqual(brief.aspect, "")

    def test_explicit_aspect_wins(self):
        intent = director.Intent(
            action="create", scenario="create", goal="做一组3张16:9的宣传图", shots=3
        )
        brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(len(brief.shots), 3)
        self.assertEqual(brief.aspect, "16:9")

    def test_auto_group_defaults_to_3_4(self):
        brief = auto.build_brief(
            {"goal": "灭霸和小浣熊以及扎啤梗挺火的，做一组梗图"}, shots=3, mock=True
        )
        self.assertEqual(len(brief.shots), 3)
        self.assertEqual(brief.aspect, "3:4")


class StyleLockTest(unittest.TestCase):
    def test_rule_shots_all_have_same_lock(self):
        shots = series_director.make_shots("灭霸和小浣熊以及扎啤梗", count=3, mock=True)
        locks = [shot["style_lock"] for shot in shots]
        self.assertTrue(all(locks))
        self.assertEqual(len(set(locks)), 1)
        self.assertEqual(locks[0], series_director.SERIES_STYLE_LOCK_DEFAULT)

    def test_explicit_style_goes_into_lock(self):
        shots = series_director.make_shots(
            "画一组宣传图", count=2, mock=True, style="电影感"
        )
        self.assertEqual(len({shot["style_lock"] for shot in shots}), 1)
        self.assertIn("电影感", shots[0]["style_lock"])

    def test_llm_locks_unified_to_first(self):
        payload = json.dumps(
            [
                {"title": "封面", "visual": "画面一", "caption": "字一", "style_lock": "厚涂霓虹夜市"},
                {"title": "展开", "visual": "画面二", "caption": "字二", "style_lock": "扁平贴纸风"},
                {"title": "收尾", "visual": "画面三", "caption": "字三", "style_lock": ""},
            ],
            ensure_ascii=False,
        )
        shots = series_director.make_shots("做一组图", count=3, chat_fn=lambda a, b: payload)
        self.assertEqual(len(shots), 3)
        self.assertEqual({shot["style_lock"] for shot in shots}, {"厚涂霓虹夜市"})

    def test_llm_garbage_falls_back_with_lock(self):
        shots = series_director.make_shots("做一组图", count=3, chat_fn=lambda a, b: "乱码")
        self.assertEqual(len(shots), 3)
        self.assertTrue(all(shot["style_lock"] for shot in shots))
        self.assertEqual(len({shot["style_lock"] for shot in shots}), 1)

    def test_caption_style_whitelisted(self):
        payload = json.dumps(
            [
                {"title": "封面", "visual": "画面一", "caption_style": "poster"},
                {"title": "展开", "visual": "画面二", "caption_style": "怪值"},
            ],
            ensure_ascii=False,
        )
        shots = series_director.make_shots("做一组图", count=2, chat_fn=lambda a, b: payload)
        self.assertEqual(shots[0]["caption_style"], "poster")
        self.assertEqual(shots[1]["caption_style"], "")


class SeriesSizeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_all_shots_same_size_and_carry_lock(self):
        intent = director.Intent(
            action="create",
            scenario="create",
            goal="灭霸和小浣熊以及扎啤梗挺火的，做一组梗图",
            shots=3,
        )
        brief = ui._brief_from_intent(intent, "", mock=True)
        expects = resolved_size(brief)
        seen: list[dict] = []

        def fake(ctx, prompt, refs=None, size="2K", task="t2i", **kwargs):
            seen.append({"size": str(size), "prompt": str(prompt)})
            return fake_image()

        runtime = AgentRuntime(
            runs_root=self.tmp / "runs", outputs_dir=self.tmp / "out", mock=True
        )
        with patch("agent.runtime.gateway.generate", side_effect=fake):
            runtime.prepare(brief)
            summary = runtime.run()

        self.assertEqual(summary["status"], "done")
        self.assertEqual(len(seen), 3)
        self.assertEqual({row["size"] for row in seen}, {expects})
        lock = brief.shots[0]["style_lock"]
        for row in seen:
            self.assertIn(lock, row["prompt"])

    def test_shot_size_cannot_override(self):
        brief = Brief(
            goal="做一组图",
            scenario="create",
            max_images=2,
            budget_cny=1.0,
            max_seconds=300,
            aspect="3:4",
            shots=[
                {"title": "一", "visual": "画面一", "style_lock": "整组统一画风"},
                {"title": "二", "visual": "画面二", "style_lock": "整组统一画风", "size": "2048x2048"},
            ],
        )
        seen: list[str] = []

        def fake(ctx, prompt, refs=None, size="2K", task="t2i", **kwargs):
            seen.append(str(size))
            return fake_image()

        runtime = AgentRuntime(
            runs_root=self.tmp / "runs2", outputs_dir=self.tmp / "out2", mock=True
        )
        with patch("agent.runtime.gateway.generate", side_effect=fake):
            runtime.run(brief)
        self.assertEqual(seen, ["1728x2304", "1728x2304"])


if __name__ == "__main__":
    unittest.main()
