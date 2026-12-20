"""A0-3 评测基础设施测试：全部离线，输出写临时目录，不污染 eval/outputs。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eval import runner, score
from eval.runner import EvalError, load_cases, run_all


class CasesTest(unittest.TestCase):
    def test_twelve_unique_ids(self):
        cases = load_cases()
        self.assertEqual(len(cases), 12)
        ids = [case["id"] for case in cases]
        self.assertEqual(len(ids), len(set(ids)))

    def test_inputs_exist(self):
        for case in load_cases():
            for rel_path in runner.case_inputs(case):
                self.assertTrue(
                    (runner.BASE_DIR / rel_path).is_file(),
                    f"{case['id']} 的输入不存在：{rel_path}",
                )

    def test_required_fields(self):
        for case in load_cases():
            for field in ("id", "title", "scenario", "style", "mode", "hard_requirements"):
                self.assertIn(field, case, f"{case.get('id')} 缺字段 {field}")

    def test_planned_case(self):
        cases = {case["id"]: case for case in load_cases()}
        self.assertEqual(cases["multi_element_compose"]["status"], "planned")
        self.assertEqual(cases["multi_element_compose"]["scenario"], "workshop.compose")

    def test_missing_input_raises(self):
        cases = load_cases()
        cases[0] = dict(cases[0], input="assets/samples/not_exists_xxx.jpg")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cases.json"
            path.write_text(
                json.dumps({"schema_version": 1, "cases": cases}, ensure_ascii=False),
                encoding="utf-8",
            )
            with self.assertRaises(EvalError) as ctx:
                load_cases(path)
        self.assertIn("输入文件不存在", str(ctx.exception))


class ScoreTest(unittest.TestCase):
    def test_weights_sum_to_one(self):
        self.assertAlmostEqual(sum(score.WEIGHTS.values()), 1.0, places=6)

    def test_weighted_score(self):
        self.assertEqual(score.weighted_score({k: 4 for k in score.WEIGHTS}), 4.0)
        self.assertEqual(score.weighted_score({k: 3 for k in score.WEIGHTS}), 3.0)

    def test_weighted_score_rejects_missing_dimension(self):
        with self.assertRaises(EvalError):
            score.weighted_score({"subject": 4})
        with self.assertRaises(EvalError):
            score.weighted_score({k: 9 for k in score.WEIGHTS})

    def test_verdict_with_and_without_hard_fail(self):
        scores = {k: 4 for k in score.WEIGHTS}
        passed = score.verdict(scores, [])
        self.assertTrue(passed["passed"])
        self.assertEqual(passed["score"], 4.0)

        failed = score.verdict(scores, ["no_text"])
        self.assertFalse(failed["passed"])
        self.assertTrue(failed["reasons"])

    def test_parse_scores_template(self):
        template = Path(score.__file__).parent / "scores_template.csv"
        rows = score.parse_scores_csv(template)
        self.assertEqual(len(rows), 12)
        self.assertIsNone(rows["portrait_watercolor"]["scores"]["subject"])
        self.assertEqual(rows["portrait_watercolor"]["hard_fails"], [])


class RunAllTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out = Path(self._tmp.name)

    def test_run_all_mock(self):
        report = run_all(mock=True, out_dir=self.out)
        self.assertEqual(
            report["summary"], {"total": 12, "ok": 11, "failed": 0, "skipped": 1}
        )
        self.assertTrue((self.out / "report.json").is_file())
        self.assertTrue((self.out / "report.md").is_file())

        skipped = [row for row in report["cases"] if row["status"] == "skipped"]
        self.assertEqual(len(skipped), 1)
        self.assertEqual(skipped[0]["id"], "multi_element_compose")
        self.assertIn("planned", skipped[0]["reason"])

        ok_rows = [row for row in report["cases"] if row["status"] == "ok"]
        self.assertEqual(len(ok_rows), 11)
        for row in ok_rows:
            self.assertTrue(row["output"])
            self.assertEqual(row["size"], "768×768")

    def test_run_all_mock_no_network(self):
        with patch("requests.post", side_effect=AssertionError("mock 模式不应出网")):
            report = run_all(mock=True, only="portrait_watercolor", out_dir=self.out)
        self.assertEqual(report["summary"]["total"], 1)
        self.assertEqual(report["summary"]["ok"], 1)
        self.assertEqual(report["summary"]["failed"], 0)

    def test_real_requires_allow_real(self):
        with self.assertRaises(EvalError) as ctx:
            run_all(mock=False, allow_real=False, out_dir=self.out)
        self.assertIn("allow_real=True", str(ctx.exception))

    def test_real_requires_env_switch(self):
        with patch.dict("os.environ", {"EVAL_ALLOW_REAL": "0"}, clear=False):
            with self.assertRaises(EvalError) as ctx:
                run_all(mock=False, allow_real=True, out_dir=self.out)
        self.assertIn("EVAL_ALLOW_REAL", str(ctx.exception))

    def test_unknown_case_raises(self):
        with self.assertRaises(EvalError):
            run_all(mock=True, only="no_such_case", out_dir=self.out)


if __name__ == "__main__":
    unittest.main()
