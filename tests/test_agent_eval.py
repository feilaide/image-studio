"""116 号：eval 三例固化（agent_cases.json + agent_eval.py）。全离线，全部写临时目录。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval import agent_eval  # noqa: E402

CASES = agent_eval.load_agent_cases()
BY_ID = {case["id"]: case for case in CASES}


def write_cases(tmp: Path, data: dict) -> Path:
    path = tmp / f"cases_{abs(hash(json.dumps(data, sort_keys=True)))}.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


class LoadCasesTest(unittest.TestCase):
    def test_three_cases(self):
        self.assertEqual(
            [case["id"] for case in CASES],
            ["zhugeqing_meme", "fanren_bianjie", "mieba_zhapi"],
        )
        for case in CASES:
            self.assertTrue(case["goal"])
            self.assertIn(case["shots"], (1, 2, 3, 4))
            self.assertIn(case["lore_id"], ("yiren_zhugeqing", "fanren_bianjie", "meme_mieba_zhapi"))

    def test_bad_schema(self):
        with tempfile.TemporaryDirectory() as name:
            tmp = Path(name)
            base = json.loads(json.dumps({"schema_version": 1, "cases": CASES}))
            broken = dict(base, schema_version=2)
            with self.assertRaises(agent_eval.AgentEvalError):
                agent_eval.load_agent_cases(write_cases(tmp, broken))

            with self.assertRaises(agent_eval.AgentEvalError):
                agent_eval.load_agent_cases(write_cases(tmp, dict(base, cases=CASES[:2])))

    def test_bad_fields(self):
        with tempfile.TemporaryDirectory() as name:
            tmp = Path(name)

            def broken(mutate) -> Path:
                cases = json.loads(json.dumps(CASES))
                mutate(cases)
                return write_cases(tmp, {"schema_version": 1, "cases": cases})

            def dup(cases):
                cases[1]["id"] = cases[0]["id"]

            def no_goal(cases):
                cases[0]["goal"] = "  "

            def shots5(cases):
                cases[0]["shots"] = 5

            def bad_lore(cases):
                cases[0]["lore_id"] = "nope"

            for mutate in (dup, no_goal, shots5, bad_lore):
                with self.assertRaises(agent_eval.AgentEvalError):
                    agent_eval.load_agent_cases(broken(mutate))


class CheckCaseTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def check(self, case, **kwargs):
        return agent_eval.check_case(
            case,
            mock=True,
            outputs_root=self.tmp / "out",
            runs_root=self.tmp / "runs",
            **kwargs,
        )

    def test_zhugeqing(self):
        result = self.check(BY_ID["zhugeqing_meme"])
        self.assertTrue(result["ok"], [c for c in result["checks"] if not c["ok"]])
        self.assertEqual(len(result["checks"]), 7)
        self.assertTrue(all(item["ok"] for item in result["checks"]))
        self.assertEqual(result["brief"]["aspect"], "3:4")
        self.assertEqual(result["brief"]["lore_id"], "yiren_zhugeqing")
        self.assertEqual(result["brief"]["shots"], 1)
        self.assertTrue(result["brief"]["caption"])
        self.assertEqual(result["brief"]["scenario"], "meme")

    def test_fanren(self):
        result = self.check(BY_ID["fanren_bianjie"])
        self.assertTrue(result["ok"], [c for c in result["checks"] if not c["ok"]])
        self.assertEqual(result["brief"]["shots"], 3)
        self.assertEqual(result["brief"]["aspect"], "16:9")
        self.assertEqual(result["brief"]["lore_id"], "fanren_bianjie")
        self.assertEqual(len(result["finals"]), 3)
        for path in result["finals"]:
            self.assertTrue(Path(path).is_file())

    def test_mieba(self):
        result = self.check(BY_ID["mieba_zhapi"])
        self.assertTrue(result["ok"], [c for c in result["checks"] if not c["ok"]])
        self.assertEqual(result["brief"]["shots"], 3)
        # 117 号：组图没指定比例 → 整组默认 3:4
        self.assertEqual(result["brief"]["aspect"], "3:4")
        self.assertEqual(result["brief"]["lore_id"], "meme_mieba_zhapi")
        self.assertTrue(result["brief"]["caption"])

    def test_wrong_lore_only_that_check_fails(self):
        case = dict(BY_ID["zhugeqing_meme"], lore_id="nope")
        result = self.check(case)
        self.assertFalse(result["ok"])
        failed = {item["name"] for item in result["checks"] if not item["ok"]}
        self.assertEqual(failed, {"lore"})

    def test_wrong_shots_and_aspect(self):
        case = dict(BY_ID["fanren_bianjie"], shots=1, aspect="9:16")
        result = self.check(case)
        failed = {item["name"] for item in result["checks"] if not item["ok"]}
        # 期望 1 张但实际出 3 张，run_done 也会跟着不过——这里只锁 shots / aspect 必须否
        self.assertIn("shots", failed)
        self.assertIn("aspect", failed)
        self.assertFalse(result["ok"])

    def test_caption_missing(self):
        case = {
            "id": "tmp_cat",
            "title": "临时 · 画一只猫",
            "goal": "画一只猫",
            "shots": 1,
            "aspect": "",
            "lore_id": "",
            "want_caption": True,
        }
        result = self.check(case)
        failed = {item["name"] for item in result["checks"] if not item["ok"]}
        self.assertEqual(failed, {"caption"})


class RunEvalTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.out = self.tmp / "out"
        self.rep = self.tmp / "report"

    def test_all_cases(self):
        report = agent_eval.run_eval(
            mock=True, outputs_root=self.out, report_root=self.rep
        )
        self.assertEqual(report["totals"], {"total": 3, "passed": 3, "failed": 0})
        json_path = Path(report["report_path"])
        md_path = Path(report["report_md"])
        self.assertTrue(json_path.is_file())
        self.assertTrue(md_path.is_file())
        saved = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["totals"], report["totals"])
        self.assertEqual(saved["run_id"], report["run_id"])

        md = md_path.read_text(encoding="utf-8")
        for case in CASES:
            self.assertIn(case["title"], md)
        self.assertIn("总结果：3/3 通过", md)

        for case in report["cases"]:
            base = (self.out / report["run_id"] / case["id"]).resolve()
            for path in case["finals"]:
                self.assertIn(base, Path(path).resolve().parents)

    def test_single_case(self):
        report = agent_eval.run_eval(
            mock=True,
            case_id="mieba_zhapi",
            outputs_root=self.out,
            report_root=self.rep,
        )
        self.assertEqual(report["totals"]["total"], 1)
        self.assertEqual([case["id"] for case in report["cases"]], ["mieba_zhapi"])

        with self.assertRaises(agent_eval.AgentEvalError):
            agent_eval.run_eval(
                mock=True, case_id="nope", outputs_root=self.out, report_root=self.rep
            )

    def test_cli(self):
        buf = StringIO()
        with redirect_stdout(buf):
            code = agent_eval.main(
                ["--mock", "--out-root", str(self.out), "--report-root", str(self.rep)]
            )
        self.assertEqual(code, 0)
        self.assertIn("总结果：3/3 通过", buf.getvalue())

        before = list(self.out.rglob("*")) if self.out.exists() else []
        buf = StringIO()
        with patch.dict("os.environ", {}, clear=False) as env:
            env.pop("EVAL_ALLOW_REAL", None)
            with redirect_stdout(buf):
                code = agent_eval.main(["--real"])
        self.assertEqual(code, 2)
        self.assertIn("EVAL_ALLOW_REAL", buf.getvalue())
        after = list(self.out.rglob("*")) if self.out.exists() else []
        self.assertEqual(len(after), len(before))


if __name__ == "__main__":
    unittest.main()
