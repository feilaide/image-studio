"""115 号：自动创作 CLI 的组图支持（分镜 + 梗卡 + 字幕 + 画幅）。零联网，全部 mock。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent import auto

SERIES_TEXT = "帮我做一组3张16:9的凡人修仙传边界大战宣传图，韩立名震天南，银月可爱一点"


class BuildBriefSeriesTest(unittest.TestCase):
    def test_three_shot_series(self):
        brief = auto.build_brief({"goal": SERIES_TEXT}, mock=True)
        self.assertEqual(brief.scenario, "create")
        self.assertEqual(len(brief.shots), 3)
        self.assertEqual(brief.inputs, [])
        self.assertEqual(brief.max_images, 3)
        self.assertEqual(brief.aspect, "16:9")
        self.assertEqual(brief.extra["lore"]["id"], "fanren_bianjie")
        for shot in brief.shots:
            self.assertTrue(shot["title"])
            self.assertTrue(shot["visual"])
            self.assertTrue(shot["caption"])

    def test_meme_lore_series(self):
        brief = auto.build_brief({"goal": "灭霸和小浣熊以及扎啤梗挺火的，做一组梗图"}, mock=True)
        self.assertEqual(brief.extra["lore"]["id"], "meme_mieba_zhapi")
        self.assertEqual(len(brief.shots), 3)
        self.assertTrue(all(shot["caption"] for shot in brief.shots))

    def test_explicit_shots_and_aspect(self):
        brief = auto.build_brief({"goal": "做一个诸葛青的竖图梗图"}, shots=2, mock=True)
        self.assertEqual(len(brief.shots), 2)
        self.assertEqual(brief.aspect, "3:4")
        self.assertEqual(brief.extra["lore"]["id"], "yiren_zhugeqing")

    def test_shots_one_forces_single(self):
        brief = auto.build_brief({"goal": SERIES_TEXT}, shots=1, mock=True)
        self.assertEqual(brief.scenario, "style")
        self.assertTrue(brief.inputs)
        self.assertEqual(brief.shots, [])

    def test_shots_five_clamped(self):
        brief = auto.build_brief({"goal": SERIES_TEXT}, shots=5, mock=True)
        self.assertEqual(len(brief.shots), 4)
        self.assertEqual(brief.max_images, 4)

    def test_non_series_text_unchanged(self):
        brief = auto.build_brief({"goal": "秋天的湖边风景照，想换成水彩"}, mock=True)
        self.assertEqual(brief.scenario, "style")
        self.assertTrue(brief.inputs)
        self.assertEqual(brief.shots, [])
        self.assertTrue(brief.style)

    def test_mock_flag_passthrough(self):
        with patch("agent.auto.researcher.research", return_value={}) as research, patch(
            "agent.auto.series_director.make_shots", return_value=[
                {"title": "封面", "visual": "画面一", "caption": "字一"},
                {"title": "收尾", "visual": "画面二", "caption": "字二"},
            ]
        ) as make_shots:
            auto.build_brief({"goal": "做一组图"}, shots=2, mock=False)

        self.assertEqual(research.call_args.kwargs.get("mock"), False)
        self.assertEqual(make_shots.call_args.kwargs.get("mock"), False)


class RunBatchSeriesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.out = self.tmp / "out"
        self.runs = self.tmp / "runs"

    def test_series_batch_done(self):
        manifest = auto.run_batch(
            1, topics=[SERIES_TEXT], mock=True, outputs_dir=self.out, runs_root=self.runs,
            aspect="", shots=0, use_history=False,
        )
        item = manifest["items"][0]

        self.assertEqual(item["status"], "done")
        self.assertEqual(item["shot_count"], 3)
        self.assertEqual(len(item["finals"]), 3)
        for path in item["finals"]:
            self.assertTrue(Path(path).is_file())
        self.assertEqual(len(item["storyboard"]), 3)
        self.assertEqual(len(item["shots"]), 3)
        self.assertGreaterEqual(manifest["totals"]["images"], 3)
        self.assertTrue(Path(manifest["manifest_path"]).is_file())
        saved = json.loads(Path(manifest["manifest_path"]).read_text(encoding="utf-8"))
        self.assertEqual(saved["items"][0]["shot_count"], 3)

    def test_budget_gate_counts_shots(self):
        series = auto.run_batch(
            1, topics=[SERIES_TEXT], mock=True, outputs_dir=self.out, runs_root=self.runs,
            max_cost=0.2, use_history=False,
        )["items"][0]
        self.assertEqual(series["status"], "skipped")
        self.assertEqual(series["reason"], "预算不足")

        single = auto.run_batch(
            1, topics=["秋天的湖边风景照"], mock=True, outputs_dir=self.tmp / "out2",
            runs_root=self.runs, max_cost=0.2, use_history=False,
        )["items"][0]
        self.assertEqual(single["status"], "done")

    def test_format_manifest_lists_series(self):
        manifest = auto.run_batch(
            1, topics=[SERIES_TEXT], mock=True, outputs_dir=self.out, runs_root=self.runs,
            use_history=False,
        )
        text = auto.format_manifest(manifest)
        self.assertIn("分镜：3 张", text)
        self.assertIn("封面", text)
        self.assertIn("成品（已进作品库 outputs/）", text)
        for path in manifest["items"][0]["finals"]:
            self.assertIn(Path(path).name, text)

    def test_format_plan_series_estimate(self):
        manifest = auto.run_batch(
            1, topics=[SERIES_TEXT], mock=True, outputs_dir=self.out, runs_root=self.runs,
            plan_only=True, use_history=False,
        )
        text = auto.format_plan(manifest)
        self.assertIn("分镜：3 张", text)
        self.assertIn("预估 ¥0.36", text)

    def test_single_plan_has_no_storyboard_text(self):
        manifest = auto.run_batch(
            1, topics=["秋天的湖边风景照"], mock=True, outputs_dir=self.out,
            runs_root=self.runs, plan_only=True, use_history=False,
        )
        self.assertNotIn("分镜：", auto.format_plan(manifest))


class CliSeriesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def _capture(self, argv) -> tuple[int, str]:
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            code = auto.main(argv)
        return code, buf.getvalue()

    def test_cli_series(self):
        code, text = self._capture(
            [
                "--topic", SERIES_TEXT,
                "--out-dir", str(self.tmp / "out"),
                "--runs-dir", str(self.tmp / "runs"),
            ]
        )
        self.assertEqual(code, 0)
        self.assertIn("分镜：3 张", text)
        self.assertIn("成品", text)

    def test_cli_single_has_no_series_line(self):
        code, text = self._capture(
            [
                "--topic", "秋日湖边的风景照",
                "--out-dir", str(self.tmp / "out2"),
                "--runs-dir", str(self.tmp / "runs2"),
            ]
        )
        self.assertEqual(code, 0)
        self.assertNotIn("分镜：", text)


if __name__ == "__main__":
    unittest.main()
