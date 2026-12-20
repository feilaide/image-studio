"""A6 后端自动创作：选题 / 风格规则 / 批量闭环 / 预算闸门 / 历史去重 / CLI。"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from agent import auto


def fixture_rows():
    """热点库 fixture：3 条安全（hot 300/200/100）+ 1 条含「赌博」的不安全。"""
    return [
        {
            "id": "h1",
            "event": "打工人周一早八",
            "source": "微博",
            "style": "日系动漫",
            "meme_point": "早八人的怨念",
            "role": "打工人",
            "scene": "地铁站",
            "elements": ["工牌", "咖啡"],
            "hot_value": 300,
        },
        {
            "id": "h2",
            "event": "考研人深夜自习",
            "source": "小红书",
            "style": "国风工笔",
            "meme_point": "台灯下的坚持",
            "role": "考生",
            "scene": "自习室",
            "elements": ["台灯"],
            "hot_value": 200,
        },
        {
            "id": "h3",
            "event": "甲方又改需求",
            "source": "抖音",
            "style": "3D皮克斯",
            "meme_point": "五彩斑斓的黑",
            "role": "设计师",
            "scene": "办公室",
            "elements": ["电脑"],
            "hot_value": 100,
        },
        {
            "id": "h4",
            "event": "赌博一夜暴富",
            "source": "论坛",
            "style": "水彩",
            "meme_point": "赌一把",
            "role": "赌徒",
            "scene": "赌场",
            "elements": [],
            "hot_value": 999,
        },
    ]


class PickTopicsTest(unittest.TestCase):
    def test_pick_topics_from_candidates(self):
        picked = auto.pick_topics(3, loader=fixture_rows)
        self.assertEqual([item["id"] for item in picked], ["h1", "h2", "h3"])
        self.assertNotIn("h4", [item["id"] for item in picked])
        for item in picked:
            self.assertIn(item["direction_id"], auto.DIRECTION_IDS)
            self.assertTrue(item["goal"])
            self.assertTrue(item["extra"])
            self.assertEqual(item["kind"], "hotspot")

    def test_pick_topics_rotate_directions(self):
        picked = auto.pick_topics(3, loader=fixture_rows)
        self.assertEqual(
            [item["direction_id"] for item in picked], ["faithful", "contrast", "poster"]
        )

    def test_pick_topics_fixed_direction(self):
        picked = auto.pick_topics(3, direction="poster", loader=fixture_rows)
        self.assertEqual([item["direction_id"] for item in picked], ["poster"] * 3)

    def test_pick_topics_exclude_and_exhaust(self):
        first = auto.pick_topics(1, loader=fixture_rows)[0]
        picked = auto.pick_topics(3, loader=fixture_rows, exclude_ids=(first["id"],))
        self.assertEqual(picked[0]["id"], "h2")
        self.assertEqual(len(auto.pick_topics(10, loader=fixture_rows)), 3)
        self.assertEqual(auto.pick_topics(0, loader=fixture_rows), [])

    def test_pick_topics_from_text(self):
        picked = auto.pick_topics(3, topics="春樱湖景，赛博雨夜;春樱湖景")
        self.assertEqual(len(picked), 2)
        for item in picked:
            self.assertEqual(item["kind"], "topic")
            self.assertEqual(item["direction_id"], "free")
            self.assertEqual(item["direction_label"], "自由命题")
        self.assertEqual(picked[0]["goal"], "春樱湖景")
        self.assertEqual(picked[1]["goal"], "赛博雨夜")

    def test_sample_for_keywords(self):
        self.assertEqual(auto._sample_for("柯基梗图"), "style_sample_corgi.jpg")
        self.assertEqual(auto._sample_for("湖景"), "style_sample_lake.jpg")
        self.assertEqual(auto._sample_for("头像"), "style_sample_portrait.jpg")
        self.assertEqual(auto._sample_for("随便"), "style_sample_portrait.jpg")


class BuildBriefTest(unittest.TestCase):
    def _topic(self, style):
        return {
            "kind": "topic",
            "id": "",
            "event": "打工人周一早八",
            "goal": "打工人周一早八",
            "extra": "早八人的怨念",
            "style": style,
            "hotspot": {"event": "打工人周一早八"},
        }

    def test_build_brief_fields(self):
        topic = auto.pick_topics(1, loader=fixture_rows)[0]
        brief = auto.build_brief(topic)

        self.assertEqual(brief.scenario, "style")
        self.assertEqual(brief.max_images, 1)
        self.assertEqual(brief.mode, "轻量")
        self.assertTrue(Path(brief.inputs[0]).is_absolute())
        self.assertTrue(brief.inputs[0].endswith("style_sample_portrait.jpg"))
        self.assertEqual(brief.hard_requirements, ["no_face_change"])
        self.assertEqual(brief.hotspot["event"], "打工人周一早八")
        self.assertTrue(brief.extra["extra_text"])

    def test_build_brief_style_rules(self):
        # 候选风格是国风工笔（unreliable）→ 换成稳妥轮换第一位
        self.assertEqual(auto.build_brief(self._topic("国风工笔")).style, "水彩")
        # 可靠的候选风格保留
        self.assertEqual(auto.build_brief(self._topic("日系动漫")).style, "日系动漫")
        # 显式风格覆盖
        self.assertEqual(
            auto.build_brief(self._topic("日系动漫"), style="古典油画").style, "古典油画"
        )
        # 没有可用候选风格 → 按 index 轮换
        self.assertEqual(auto.build_brief(self._topic(""), index=1).style, "古典油画")
        # 非人像底图不勾不改脸
        brief = auto.build_brief(
            self._topic("水彩"), image=str(auto.SAMPLES_DIR / "style_sample_lake.jpg")
        )
        self.assertEqual(brief.hard_requirements, [])


class RunBatchTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.out = self.tmp / "out"
        self.runs = self.tmp / "runs"

    def _run(self, **kwargs):
        return auto.run_batch(
            loader=fixture_rows,
            mock=True,
            outputs_dir=self.out,
            runs_root=self.runs,
            **kwargs,
        )

    def test_run_batch_mock_end_to_end(self):
        manifest = self._run(count=2)

        self.assertEqual(manifest["count"], 2)
        self.assertEqual([item["status"] for item in manifest["items"]], ["done", "done"])
        self.assertEqual(manifest["totals"]["done"], 2)
        self.assertEqual(manifest["totals"]["cost_cny"], 0)
        self.assertTrue(manifest["mock"])

        finals = [Path(item["final"]) for item in manifest["items"]]
        for path in finals:
            self.assertTrue(path.is_file(), path)
            self.assertEqual(path.parent.resolve(), self.out.resolve())
            self.assertTrue(path.name.startswith("agent_"))
        self.assertNotEqual(manifest["items"][0]["run_id"], manifest["items"][1]["run_id"])

        path = self.runs / "auto" / manifest["batch_id"] / "manifest.json"
        self.assertTrue(path.is_file())
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["batch_id"], manifest["batch_id"])
        self.assertEqual(len(saved["items"]), 2)
        self.assertEqual(saved["mock"], True)

    def test_run_batch_plan_only_no_files(self):
        manifest = self._run(count=2, plan_only=True)

        self.assertEqual([item["status"] for item in manifest["items"]], ["planned", "planned"])
        self.assertNotIn("manifest_path", manifest)
        self.assertEqual(list(self.tmp.rglob("*")), [])

    def test_run_batch_budget_skips(self):
        manifest = self._run(count=3, max_cost=0.15)

        statuses = [item["status"] for item in manifest["items"]]
        self.assertEqual(statuses, ["done", "skipped", "skipped"])
        for item in manifest["items"][1:]:
            self.assertIn("预算", item["reason"])
        self.assertEqual(manifest["totals"]["skipped"], 2)
        self.assertEqual(len(list(self.out.iterdir())), 1)

    def test_run_batch_history_dedupe(self):
        first = self._run(count=2, use_history=True)
        used_file = self.runs / "auto" / "used.json"
        self.assertTrue(used_file.is_file())
        used = json.loads(used_file.read_text(encoding="utf-8"))["ids"]
        self.assertEqual(len(used), 2)

        second = self._run(count=2, use_history=True)
        self.assertEqual(second["count"], 1)
        self.assertEqual(second["items"][0]["topic_id"], "h3")


class FormatTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_format_manifest_text(self):
        manifest = auto.run_batch(
            2,
            loader=fixture_rows,
            mock=True,
            outputs_dir=self.tmp / "out",
            runs_root=self.tmp / "runs",
        )
        text = auto.format_manifest(manifest)

        self.assertIn("批次", text)
        self.assertIn("打工人周一早八", text)
        self.assertIn("成功", text)
        self.assertIn("批次清单", text)
        self.assertIn("agent_", text)

        plan = auto.run_batch(
            2,
            loader=fixture_rows,
            mock=True,
            outputs_dir=self.tmp / "out2",
            runs_root=self.tmp / "runs2",
            plan_only=True,
        )
        plan_text = auto.format_plan(plan)
        self.assertIn("预估", plan_text)
        self.assertIn("没有出图", plan_text)


class CliTest(unittest.TestCase):
    def test_cli_plan_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = auto.main(
                    [
                        "--topics",
                        "春樱湖景,雨夜",
                        "--plan-only",
                        "--out-dir",
                        str(root),
                        "--runs-dir",
                        str(root),
                    ]
                )

            self.assertEqual(code, 0)
            output = buffer.getvalue()
            self.assertIn("春樱湖景", output)
            self.assertIn("预估", output)
            self.assertEqual(list(root.rglob("*")), [])

    def test_cli_topic_flag_keeps_sentence_whole(self):
        """--topic 是整句单条：带中文逗号/顿号也不拆成多条。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = auto.main(
                    [
                        "--topic",
                        "黄昏湖畔，古典油画；不要文字",
                        "--style",
                        "古典油画",
                        "--plan-only",
                        "--out-dir",
                        str(root),
                        "--runs-dir",
                        str(root),
                    ]
                )

            self.assertEqual(code, 0)
            output = buffer.getvalue()
            self.assertIn("选题 1 条", output)
            self.assertIn("黄昏湖畔，古典油画；不要文字", output)


if __name__ == "__main__":
    unittest.main()
