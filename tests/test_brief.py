"""A1-1 意图解析测试：纯规则、离线、只用临时目录做输入图。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from agent.brief import (
    BriefError,
    brief_summary,
    detect_style,
    parse_brief,
    validate_brief,
)
from agent.contracts import Brief

# 内置风格库里必然存在的三个风格名，避免调用 list_styles 触发目录创建
STYLE_NAMES = ["古典油画", "水彩", "电影感", "赛博朋克", "国风工笔"]


class BaseCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.image = self.tmp / "portrait.png"
        self.image.write_bytes(b"\x89PNG\r\n\x1a\n")

    def brief(self, text: str, inputs: list[str] | None = None) -> Brief:
        return parse_brief(
            text,
            inputs=[str(self.image)] if inputs is None else inputs,
            style_names=STYLE_NAMES,
        )


class ParseTest(BaseCase):
    def test_portrait_sentence(self):
        brief = self.brief("把这张图改成水彩，别改脸，别加字")
        self.assertEqual(brief.scenario, "style")
        self.assertEqual(brief.style, "水彩")
        self.assertEqual(brief.mode, "标准")
        self.assertIn("no_face_change", brief.hard_requirements)
        self.assertIn("no_text", brief.hard_requirements)

    def test_deep_sentence(self):
        # 99 号：不再区分轻量/彻底，说「彻底」也走标准渲染档
        brief = self.brief("用赛博朋克彻底重绘，保持构图")
        self.assertEqual(brief.mode, "标准")
        self.assertIn("keep_composition", brief.hard_requirements)

    def test_compose_sentence(self):
        brief = self.brief("做一张格温+卡皮巴拉的水彩合成")
        self.assertEqual(brief.scenario, "compose")
        self.assertEqual(brief.style, "水彩")

    def test_meme_sentence(self):
        self.assertEqual(self.brief("做个梗图").scenario, "meme")

    def test_color_sentence(self):
        self.assertEqual(self.brief("帮我调一下色，亮一点").scenario, "color")

    def test_longest_style_match(self):
        self.assertEqual(detect_style("做成国风工笔", STYLE_NAMES), "国风工笔")
        self.assertEqual(self.brief("做成国风工笔").style, "国风工笔")

    def test_empty_text(self):
        with self.assertRaises(BriefError) as ctx:
            parse_brief("   ")
        self.assertIn("请先描述想做什么", str(ctx.exception))


class ValidateTest(BaseCase):
    def test_missing_style(self):
        brief = self.brief("把这张图改一下")
        with self.assertRaises(BriefError) as ctx:
            validate_brief(brief)
        self.assertIn("缺少风格", str(ctx.exception))

    def test_missing_input(self):
        brief = self.brief("改成水彩", inputs=[])
        with self.assertRaises(BriefError) as ctx:
            validate_brief(brief)
        self.assertIn("1 张输入图", str(ctx.exception))

    def test_unknown_style(self):
        brief = self.brief("改成不存在的风格")
        brief.style = "不存在的风格"
        with self.assertRaises(BriefError) as ctx:
            validate_brief(brief)
        self.assertIn("不存在", str(ctx.exception))

    def test_budget_overflow(self):
        brief = self.brief("改成水彩")
        brief.max_images = 9
        with self.assertRaises(BriefError) as ctx:
            validate_brief(brief)
        self.assertIn("最多 4 张", str(ctx.exception))

    def test_relative_input_resolved(self):
        brief = self.brief("改成水彩")
        brief.inputs = ["assets/samples/style_sample_portrait_watercolor.jpg"]
        validate_brief(brief)
        self.assertTrue(Path(brief.inputs[0]).is_absolute())
        self.assertEqual(brief.source_image, brief.inputs[0])


class ContractCompatTest(unittest.TestCase):
    def test_old_brief_from_dict(self):
        brief = Brief.from_dict({"goal": "x", "scenario": "style"})
        self.assertEqual(brief.mode, "标准")
        self.assertEqual(brief.hard_requirements, [])
        self.assertEqual(brief.inputs, [])
        self.assertEqual(brief.max_seconds, 180)
        self.assertEqual(brief.hotspot, {})

    def test_new_brief_round_trip(self):
        brief = Brief(
            goal="改成水彩",
            scenario="style",
            style="水彩",
            mode="彻底",
            hard_requirements=["no_text"],
            inputs=["a.png"],
            max_seconds=240,
            hotspot={"enabled": True, "query": "水彩"},
        )
        again = Brief.from_dict(brief.to_dict())
        self.assertEqual(again.to_dict(), brief.to_dict())


class SummaryTest(BaseCase):
    def test_brief_summary(self):
        brief = self.brief("把这张图改成水彩，别改脸，别加字")
        validate_brief(brief)
        summary = brief_summary(brief)
        self.assertIn("水彩", summary)
        self.assertIn("1 张输入", summary)
        self.assertIn("风格化", summary)

    def test_brief_summary_with_hotspot(self):
        brief = self.brief("把这张图改成水彩")
        validate_brief(brief)
        brief.hotspot = {"event": "GEN vs BLG"}

        summary = brief_summary(brief)
        self.assertIn("热点：GEN vs BLG", summary)
        self.assertTrue(summary.endswith("热点：GEN vs BLG"))

    def test_brief_summary_color_hides_style(self):
        brief = self.brief("帮我调一下色，亮一点")
        self.assertEqual(brief.scenario, "color")
        summary = brief_summary(brief)
        self.assertNotIn("风格：", summary)
        self.assertIn("本地调色", summary)

    def test_brief_summary_meme_refs(self):
        brief = self.brief("做个梗图", inputs=[str(self.image), str(self.image)])
        self.assertEqual(brief.scenario, "meme")
        summary = brief_summary(brief)
        self.assertIn("参考 2 张", summary)
        self.assertNotIn("2 张输入", summary)


if __name__ == "__main__":
    unittest.main()
