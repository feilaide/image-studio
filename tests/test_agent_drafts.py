"""Agent 草稿工具（agent/tools.py）的 3 条冒烟测试：纯本地。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from agent import tools


class ToolsTest(unittest.TestCase):
    def test_match_style_uses_alias(self):
        with patch("agent.tools.style_names", return_value=["古典油画", "水彩"]):
            self.assertEqual(tools.match_style("做成油画"), "古典油画")
            self.assertEqual(tools.match_style("换成水彩"), "水彩")
            self.assertEqual(tools.match_style("随便看看"), "")

    def test_image_health_solid_vs_gradient(self):
        solid = Image.new("RGB", (256, 256), (128, 128, 128))
        self.assertFalse(tools.image_health(solid)["ok"])

        ramp = np.tile(np.linspace(0, 255, 256, dtype=np.uint8)[None, :, None], (256, 1, 3))
        gradient = Image.fromarray(ramp, mode="RGB")
        health = tools.image_health(gradient)
        self.assertTrue(health["ok"])
        self.assertEqual(health["w"], 256)

    def test_save_compare_writes_file(self):
        before = Image.new("RGB", (96, 96), (200, 180, 160))
        after = Image.new("RGB", (96, 96), (120, 140, 200))
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "compare.jpg"
            written = tools.save_compare(before, after, target)
            self.assertEqual(Path(written), target)
            self.assertTrue(target.is_file())
            self.assertGreater(target.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
