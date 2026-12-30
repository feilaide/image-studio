"""105 号：画幅（aspect）全链路测试。零联网、全部 mock / 临时目录。

覆盖：识别与归一 → Brief 字段与校验 → 尺寸解析 → 计划参数 → 运行时 mock 成品比例
→ 网关 ledger 记的 size → stylize 请求体 payload → 导演意图 → 对话 Brief 组装。
"""
from __future__ import annotations

import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

from agent.brief import (
    ASPECT_SIZES,
    BriefError,
    brief_summary,
    detect_aspect,
    normalize_aspect,
    parse_brief,
    resolved_size,
    validate_brief,
)
from agent.contracts import Brief
from agent import director
from agent.planner import plan
from agent.runtime import AgentRuntime
from modules import gateway


class BaseCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.image = self.tmp / "portrait.png"
        Image.new("RGB", (128, 128), (180, 140, 120)).save(self.image)

    def make_brief(self, **kwargs) -> Brief:
        data = {
            "goal": "把这张图改成水彩，别改脸",
            "scenario": "style",
            "style": "水彩",
            "inputs": [str(self.image)],
            "max_images": 1,
            "budget_cny": 0.5,
            "max_seconds": 120,
        }
        data.update(kwargs)
        return Brief(**data)


class DetectTest(unittest.TestCase):
    def test_keywords(self):
        self.assertEqual(detect_aspect("做竖图，比例自定"), "3:4")
        self.assertEqual(detect_aspect("做个开屏海报"), "9:16")
        self.assertEqual(detect_aspect("方形头像"), "1:1")
        self.assertEqual(detect_aspect("手机壁纸"), "3:4")
        self.assertEqual(detect_aspect("电脑壁纸"), "16:9")

    def test_explicit_ratio_wins(self):
        self.assertEqual(detect_aspect("9：16 竖屏开屏"), "9:16")
        self.assertEqual(detect_aspect("16:9 横版宣传图"), "16:9")
        self.assertEqual(detect_aspect("3x4 竖图"), "3:4")
        self.assertEqual(detect_aspect("21*9 超宽"), "21:9")

    def test_unknown(self):
        self.assertEqual(detect_aspect("正常比例"), "")
        self.assertEqual(detect_aspect("做一张宣传图"), "")
        self.assertEqual(detect_aspect(""), "")
        # 表外比例不当画幅
        self.assertEqual(detect_aspect("7:5 的图"), "")

    def test_normalize(self):
        for raw in ("3:4", "3：4", "3x4", "3X4", "3×4", "3*4", "3/4", "3比4"):
            self.assertEqual(normalize_aspect(raw), "3:4", raw)
        self.assertEqual(normalize_aspect("7:5"), "")
        self.assertEqual(normalize_aspect(""), "")


class BriefAspectTest(BaseCase):
    def test_parse_brief_detects_aspect(self):
        brief = parse_brief("把这张图改成水彩，做竖图", inputs=[str(self.image)])
        self.assertEqual(brief.aspect, "3:4")
        self.assertIn("画幅 3:4", brief_summary(brief))

    def test_parse_brief_without_aspect_keeps_old_summary(self):
        brief = self.make_brief()
        validate_brief(brief)
        self.assertEqual(brief.aspect, "")
        self.assertEqual(
            brief_summary(brief),
            "风格化｜风格：水彩｜1 张输入｜预算 ¥0.50 / 1 张",
        )

    def test_validate_rejects_unknown_aspect(self):
        brief = self.make_brief(aspect="7:5")
        with self.assertRaises(BriefError) as ctx:
            validate_brief(brief)
        self.assertIn("不认识的画幅", str(ctx.exception))

    def test_validate_normalizes_aspect(self):
        brief = self.make_brief(aspect="3：4")
        validate_brief(brief)
        self.assertEqual(brief.aspect, "3:4")

    def test_resolved_size(self):
        self.assertEqual(resolved_size(self.make_brief(aspect="3:4")), "1728x2304")
        self.assertEqual(resolved_size(self.make_brief(aspect="9:16")), "1600x2848")
        self.assertEqual(resolved_size(self.make_brief()), "2K")
        self.assertEqual(resolved_size(self.make_brief(output_size="4K")), "4K")
        self.assertEqual(len(ASPECT_SIZES), 8)

    def test_plan_style_step_carries_size(self):
        brief = self.make_brief(aspect="3:4")
        steps = plan(brief).steps
        self.assertEqual(steps[0].kind, "style.transfer")
        self.assertEqual(steps[0].params["size"], "1728x2304")


class RenderSizeTest(BaseCase):
    def test_mock_dims(self):
        from modules.gateway import _mock_dims

        self.assertEqual(_mock_dims("1728x2304"), (576, 768))
        self.assertEqual(_mock_dims("1600x2848"), (432, 768))
        self.assertEqual(_mock_dims("2848x1600"), (768, 432))
        self.assertEqual(_mock_dims("2K"), (768, 768))
        self.assertEqual(_mock_dims("abc"), (768, 768))

    def test_runtime_mock_aspect_output(self):
        runtime = AgentRuntime(
            runs_root=self.tmp / "runs", outputs_dir=self.tmp / "outputs", mock=True
        )
        summary = runtime.run(self.make_brief(aspect="3:4"))

        self.assertEqual(summary["status"], "done")
        final = Path(summary["final"])
        self.assertTrue(final.is_file())
        with Image.open(final) as im:
            self.assertEqual(im.size, (576, 768))

    def test_gateway_ledger_records_size(self):
        run = gateway.new_run("画幅", mock=True, runs_root=self.tmp / "runs")
        img = Image.new("RGB", (64, 64), "white")
        out = gateway.stylize(run, img, "水彩", full_prompt="x", size="1728x2304")

        self.assertEqual(out.size, (576, 768))
        rows = [
            json.loads(line)
            for line in (run.dir / "calls.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual(rows[-1]["size"], "1728x2304")

    def test_stylize_payload_passes_size(self):
        from modules import stylize as stylize_mod

        result_img = Image.new("RGB", (32, 32), (10, 20, 30))
        buf = io.BytesIO()
        result_img.save(buf, format="JPEG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        captured: dict = {}

        def fake_post(url, json=None, headers=None, timeout=None):
            captured["json"] = json
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"data": [{"b64_json": b64}]}
            resp.text = ""
            return resp

        img = Image.new("RGB", (64, 64), "white")
        with patch("modules.stylize.requests.post", side_effect=fake_post), patch.object(
            stylize_mod, "ARK_API_KEY", "test-key"
        ), patch.object(stylize_mod, "ARK_EP_SEEDREAM", "ep-test"):
            stylize_mod.stylize(img, "水彩", size="1728x2304")
            self.assertEqual(captured["json"]["size"], "1728x2304")

            stylize_mod.stylize(img, "水彩")
            self.assertEqual(captured["json"]["size"], "2K")


class IntentAspectTest(BaseCase):
    def test_rules_detects_aspect(self):
        intent = director.intent_from_rules("把这张图做成竖图", has_input=True)
        self.assertEqual(intent.aspect, "3:4")
        self.assertEqual(intent.to_dict()["aspect"], "3:4")

    def test_json_aspect(self):
        intent = director.intent_from_json(
            {"action": "create", "scenario": "style", "style": "水彩", "aspect": "9:16"},
            "做张海报",
            has_input=True,
        )
        self.assertEqual(intent.aspect, "9:16")

    def test_json_bad_aspect_falls_back_to_text(self):
        intent = director.intent_from_json(
            {"action": "create", "scenario": "style", "style": "水彩", "aspect": "7:5"},
            "做一张 16:9 的横版图",
            has_input=True,
        )
        self.assertEqual(intent.aspect, "16:9")

    def test_brief_from_intent(self):
        from agent.ui import _brief_from_intent

        intent = director.Intent(
            action="create", scenario="style", style="水彩", aspect="16:9",
            goal="把这张图改成水彩，做横图",
        )
        brief = _brief_from_intent(intent, str(self.image), mock=True)
        self.assertEqual(brief.aspect, "16:9")

        # intent 没带画幅时，从 goal 里再认一次
        fallback = director.Intent(
            action="create", scenario="style", style="水彩", goal="做成竖图的宣传照"
        )
        self.assertEqual(_brief_from_intent(fallback, str(self.image), mock=True).aspect, "3:4")


if __name__ == "__main__":
    unittest.main()
