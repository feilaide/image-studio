"""119 号：组级体检 lint_series + summary/format_summary 接线。零联网、临时目录。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from agent import series_director, ui
from agent.contracts import Brief
from agent.runtime import AgentRuntime


def noise_image(size: int = 256, seed: int = 3) -> Image.Image:
    rng = np.random.default_rng(seed)
    data = rng.integers(0, 256, (size, size, 3), dtype=np.uint8)
    return Image.fromarray(data, "RGB")


class LintSeriesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def make(self, name: str, size: int, seed: int = 1) -> str:
        path = self.tmp / name
        noise_image(size=size, seed=seed).save(path)
        return str(path)

    def test_same_size_no_warning(self):
        rows = [
            {"image": self.make("a.jpg", 128), "passed": True},
            {"image": self.make("b.jpg", 128, 2), "passed": True},
            {"image": self.make("c.jpg", 128, 3), "passed": True},
        ]
        self.assertEqual(series_director.lint_series(rows), [])

    def test_size_mismatch_one_warning(self):
        rows = [
            {"image": self.make("a.jpg", 128), "passed": True},
            {"image": self.make("b.jpg", 128, 2), "passed": True},
            {"image": self.make("c.jpg", 196, 3), "passed": True},
        ]
        warnings = series_director.lint_series(rows)
        self.assertEqual(len(warnings), 1)
        self.assertIn("组图画幅不统一", warnings[0])
        self.assertIn("第 3 张 196x196", warnings[0])
        self.assertIn("（第 1 张 128x128）", warnings[0])

    def test_failed_and_missing_rows(self):
        rows = [
            {"image": self.make("a.jpg", 128), "passed": True},
            {"image": self.make("b.jpg", 128, 2), "passed": False},
            {"image": "", "passed": False, "error": "boom"},
        ]
        warnings = series_director.lint_series(rows)
        self.assertIn("第 2 张评审未通过", warnings)
        self.assertIn("第 3 张没出成", warnings)

    def test_too_few_rows(self):
        self.assertEqual(series_director.lint_series([]), [])
        self.assertEqual(
            series_director.lint_series([{"image": self.make("a.jpg", 64), "passed": False}]),
            [],
        )


class SeriesWarningsWiringTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.image = self.tmp / "src.png"
        noise_image(seed=9).save(self.image)

    def make_brief(self) -> Brief:
        return Brief(
            goal="做一组国风工笔画分镜",
            scenario="style",
            style="水彩",
            inputs=[str(self.image)],
            max_images=2,
            budget_cny=1.0,
            max_seconds=300,
            shots=[
                {"title": "封面", "visual": "第 1 张：主体立于台阶"},
                {"title": "收尾", "visual": "第 2 张：主体回头"},
            ],
        )

    def runtime(self) -> AgentRuntime:
        return AgentRuntime(
            runs_root=self.tmp / "runs", outputs_dir=self.tmp / "outputs", mock=True
        )

    def test_mock_series_has_no_warning(self):
        summary = self.runtime().run(self.make_brief())
        self.assertEqual(summary["status"], "done")
        self.assertEqual(summary["series_warnings"], [])
        self.assertNotIn("⚠️", ui.format_summary(summary))

    def test_mixed_sizes_warn(self):
        calls = {"n": 0}

        def fake_generate(ctx, prompt, refs=None, size="2K", **kwargs):
            calls["n"] += 1
            return noise_image(size=256 if calls["n"] == 1 else 300, seed=calls["n"])

        with patch("agent.runtime.gateway.generate", side_effect=fake_generate):
            summary = self.runtime().run(self.make_brief())

        self.assertEqual(summary["status"], "done")
        self.assertTrue(any("组图画幅不统一" in w for w in summary["series_warnings"]))
        self.assertIn("> ⚠️", ui.format_summary(summary))


class SeriesCaptionStyleTest(unittest.TestCase):
    """120 号：组图第 1 张按 poster 画字。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.image = self.tmp / "src.png"
        noise_image(seed=9).save(self.image)

    def test_first_shot_uses_poster(self):
        brief = Brief(
            goal="凡人修仙传边界大战宣传组图",
            scenario="create",
            shots=[
                {"title": "封面", "visual": "韩立立于法阵中央", "caption": "名震天南", "caption_style": "poster"},
                {"title": "对峙", "visual": "银月偷瞄", "caption": "这个二五仔", "caption_style": "subtitle"},
                {"title": "收尾", "visual": "天南修士列阵", "caption": "稳了", "caption_style": "subtitle"},
            ],
            max_images=3,
            budget_cny=1.0,
            max_seconds=300,
        )
        styles: list[str] = []

        def fake_draw(image, text, style="subtitle", font_path=None):
            styles.append(style)
            return image

        with patch("modules.caption.draw_caption", side_effect=fake_draw):
            summary = AgentRuntime(
                runs_root=self.tmp / "runs", outputs_dir=self.tmp / "outputs", mock=True
            ).run(brief)

        self.assertEqual(summary["status"], "done")
        self.assertEqual([row["caption_style"] for row in summary["shots"]], ["poster", "subtitle", "subtitle"])
        self.assertEqual(styles, ["poster", "subtitle", "subtitle"])
        self.assertEqual(summary["series_warnings"], [])


if __name__ == "__main__":
    unittest.main()
