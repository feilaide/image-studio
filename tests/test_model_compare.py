"""122 号：生图模型同题横评脚本（全离线：dry-run / 门禁 / fake gateway）。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from eval import model_compare  # noqa: E402


def run_main(argv):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = model_compare.main(argv)
    return code, out.getvalue(), err.getvalue()


class ParseTest(unittest.TestCase):
    def test_unknown_model(self):
        code, _, err = run_main(["--models", "nope-model"])
        self.assertEqual(code, 2)
        self.assertIn("未注册的模型", err)

    def test_unknown_case(self):
        code, _, err = run_main(["--cases", "nope-case"])
        self.assertEqual(code, 2)
        self.assertIn("未知用例", err)

    def test_chat_model_rejected(self):
        code, _, err = run_main(["--models", "ark-chat"])
        self.assertEqual(code, 2)
        self.assertIn("不生成图片", err)

    def test_parse_defaults(self):
        models = model_compare.parse_models("")
        self.assertTrue(models)
        self.assertTrue(all(model_compare.policy.MODELS[m].kind == "image" for m in models))
        self.assertEqual(model_compare.parse_cases(""), model_compare.CASE_IDS)


class DryRunTest(unittest.TestCase):
    def test_no_calls_and_estimate(self):
        with patch("modules.gateway.generate") as spy:
            code, out, _ = run_main(
                ["--models", "seedream-4.0,qwen-image", "--cases", "roast_zhugeqing,thanos_street"]
            )
        self.assertEqual(code, 0)
        self.assertEqual(spy.call_count, 0)
        self.assertIn("seedream-4.0 · roast_zhugeqing", out)
        self.assertIn("qwen-image · thanos_street", out)
        self.assertIn("预估 ¥", out)
        self.assertIn("dry-run 未发请求", out)


class RealGateTest(unittest.TestCase):
    def test_real_without_allow_flag(self):
        with patch("modules.gateway.generate") as spy:
            code, _, err = run_main(["--real"])
        self.assertEqual(code, 2)
        self.assertEqual(spy.call_count, 0)
        self.assertIn("--allow-real-api", err)

    def test_real_without_env(self):
        env = dict(os.environ)
        env.pop("EVAL_ALLOW_REAL", None)
        with patch.dict(os.environ, env, clear=True):
            with patch("modules.gateway.generate") as spy:
                code, _, err = run_main(["--real", "--allow-real-api"])
        self.assertEqual(code, 2)
        self.assertEqual(spy.call_count, 0)
        self.assertIn("EVAL_ALLOW_REAL=1", err)


class RealRunTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.chars = self.tmp / "characters"
        self.chars.mkdir()
        for name, color in (("诸葛青.jpg", (40, 90, 160)), ("银月.jpg", (200, 200, 220))):
            Image.new("RGB", (48, 48), color).save(self.chars / name)
        self.calls: list[dict] = []

    def fake_generate(self, ctx, prompt, refs=None, size="2K", *, task="image.create", model=None):
        self.calls.append({"model": model, "prompt": prompt, "refs": refs, "size": size, "task": task})
        return Image.new("RGB", (64, 64), (12, 34, 56))

    def test_rows_files_and_skip(self):
        argv = [
            "--real",
            "--allow-real-api",
            "--models",
            "seedream-4.0,qwen-image,zimage",
            "--cases",
            "roast_zhugeqing,cute_yinyue,thanos_street",
            "--out-root",
            str(self.tmp / "out"),
            "--report-root",
            str(self.tmp / "rep"),
        ]
        with patch.object(model_compare, "CHARACTERS_DIR", self.chars):
            with patch.dict(os.environ, {"EVAL_ALLOW_REAL": "1"}):
                with patch("modules.gateway.generate", side_effect=self.fake_generate):
                    code, out, _ = run_main(argv)

        self.assertEqual(code, 0)
        self.assertIn("成功 7/9 张", out)

        report = json.loads((self.tmp / "rep" / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["models"], ["seedream-4.0", "qwen-image", "zimage"])
        self.assertEqual(report["cases"], ["roast_zhugeqing", "cute_yinyue", "thanos_street"])
        self.assertEqual(len(report["rows"]), 9)
        self.assertEqual(report["totals"]["ok"], 7)
        self.assertEqual(report["totals"]["skipped"], 2)
        self.assertEqual(report["totals"]["failed"], 0)
        # 估算费用 = 0.12*3 + 0.05*3 + 0.02*1
        self.assertAlmostEqual(report["totals"]["cost_cny"], 0.53, places=2)

        skipped = [row for row in report["rows"] if row["status"] == "skipped"]
        self.assertEqual({row["model"] for row in skipped}, {"zimage"})
        self.assertTrue(all(row["error"] == "不支持参考图" for row in skipped))

        for row in report["rows"]:
            if row["status"] == "ok":
                path = Path(row["file"])
                self.assertTrue(path.is_file(), path)
                self.assertEqual(row["size"], "64x64")

        # qwen-image 带图用例只传 1 张（≤3），zimage 只跑无图用例
        qwen_refs = [
            call["refs"] for call in self.calls if call["model"] == "qwen-image"
        ]
        self.assertEqual([len(refs) if refs else 0 for refs in qwen_refs], [1, 1, 0])
        zimage_calls = [call for call in self.calls if call["model"] == "zimage"]
        self.assertEqual(len(zimage_calls), 1)
        self.assertIsNone(zimage_calls[0]["refs"])
        self.assertTrue(all(call["size"] == "2K" and call["task"] == "image.create" for call in self.calls))

        md = (self.tmp / "rep" / "report.md").read_text(encoding="utf-8")
        self.assertIn("| 模型 | 用例 | 结果 |", md)

    def test_missing_refs_run_text_only(self):
        empty = self.tmp / "no_refs"
        empty.mkdir()
        with patch.object(model_compare, "CHARACTERS_DIR", empty):
            with patch.dict(os.environ, {"EVAL_ALLOW_REAL": "1"}):
                with patch("modules.gateway.generate", side_effect=self.fake_generate):
                    code, _, _ = run_main(
                        [
                            "--real",
                            "--allow-real-api",
                            "--models",
                            "zimage",
                            "--cases",
                            "roast_zhugeqing",
                            "--out-root",
                            str(self.tmp / "out2"),
                            "--report-root",
                            str(self.tmp / "rep2"),
                        ]
                    )
        self.assertEqual(code, 0)
        self.assertEqual(len(self.calls), 1)
        self.assertIsNone(self.calls[0]["refs"])


if __name__ == "__main__":
    unittest.main()
