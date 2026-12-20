"""A0-2 执行器与运行记录测试：全部本地 mock，不发请求，不读真实 .env 值。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent.contracts import Plan, Step, StepResult
from agent.executor import Executor, ExecutorError
from agent.runs import RunStore, RunStoreError
from modules import gateway


def make_plan(*kinds: str) -> Plan:
    return Plan(
        steps=[
            Step(id=f"s{index + 1}", kind=kind, title=f"步骤{index + 1}")
            for index, kind in enumerate(kinds)
        ]
    )


class BaseCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.run = gateway.new_run("测试执行器", mock=True, runs_root=self.tmp)
        self.store = RunStore(self.tmp)

    def events(self) -> list[dict]:
        path = self.store.run_dir(self.run.run_id) / "events.jsonl"
        if not path.is_file():
            return []
        return [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def load_state(self) -> dict:
        return self.store.load(self.run.run_id)

    def seed_state(self, plan: Plan, status: str = "pending") -> None:
        state = {
            "run_id": self.run.run_id,
            "goal": self.run.goal,
            "brief": {"goal": self.run.goal, "scenario": "auto"},
            "plan": plan.to_dict(),
            "status": status,
            "cursor": 0,
            "budget": self.run.budget.snapshot(),
            "mock": True,
            "created_at": "2026-12-13T15:00:00",
            "artifacts": {},
            "error": "",
        }
        self.store.create(state)


class ContractsTest(BaseCase):
    def test_plan_roundtrip(self):
        plan = Plan(
            steps=[
                Step(id="s1", kind="style", title="风格化", attempts=2, error="旧错误",
                     output={"img": "a.png"}),
                Step(id="s2", kind="draw", title="加字"),
            ]
        )
        restored = Plan.from_dict(plan.to_dict())
        self.assertEqual(restored.to_dict(), plan.to_dict())
        self.assertEqual(restored.steps[0].attempts, 2)
        self.assertEqual(restored.steps[0].output, {"img": "a.png"})

    def test_legacy_step_gets_defaults(self):
        step = Step.from_dict({"id": "s1", "kind": "style", "title": "旧步骤"})
        self.assertEqual(step.attempts, 0)
        self.assertEqual(step.error, "")
        self.assertEqual(step.output, {})
        self.assertEqual(step.status, "pending")
        self.assertEqual(Plan.from_dict(None).steps, [])
        self.assertTrue(Plan().is_done())


class RunStoreTest(BaseCase):
    def test_create_save_load_roundtrip(self):
        state = {
            "run_id": "r_roundtrip",
            "goal": "目标",
            "brief": {"goal": "目标", "scenario": "style"},
            "plan": {"steps": []},
            "status": "pending",
            "cursor": 0,
            "budget": {"max_images": 3, "max_cost_cny": 1.0, "max_seconds": 180,
                       "images_used": 0, "cost_used_cny": 0.0},
            "mock": True,
            "created_at": "2026-12-13T15:00:00",
            "artifacts": {},
            "error": "",
        }
        self.assertEqual(self.store.create(state), "r_roundtrip")
        loaded = self.store.load("r_roundtrip")
        self.assertEqual(loaded["schema_version"], 1)
        self.assertTrue(loaded["updated_at"])
        self.assertTrue((self.store.run_dir("r_roundtrip") / "artifacts").is_dir())

        loaded["status"] = "running"
        loaded["custom_key"] = 123
        self.store.save(loaded)
        again = self.store.load("r_roundtrip")
        self.assertEqual(again["status"], "running")
        self.assertEqual(again["custom_key"], 123)

    def test_invalid_run_id(self):
        for bad in ("../x", "a/b", "a\\b", "", ".."):
            with self.assertRaises(RunStoreError) as ctx:
                self.store.run_dir(bad)
            self.assertIn("非法 run_id", str(ctx.exception))

    def test_load_missing_raises(self):
        with self.assertRaises(RunStoreError):
            self.store.load("not_exists")

    def test_list_recent_supports_both_schemas(self):
        self.store.create({
            "run_id": "r_brief",
            "goal": "顶层旧目标",
            "brief": {"goal": "brief 里的目标", "scenario": "style"},
            "status": "done",
            "created_at": "2026-12-13T10:00:00",
            "budget": {"images_used": 1, "cost_used_cny": 0.12},
        })
        self.store.create({
            "run_id": "r_plain",
            "goal": "只有顶层目标",
            "status": "failed",
            "created_at": "2026-12-13T11:00:00",
            "budget": {"images_used": 2, "cost_used_cny": 0.24},
        })
        rows = {row["run_id"]: row for row in self.store.list_recent(10)}
        self.assertEqual(rows["r_brief"]["goal"], "brief 里的目标")
        self.assertEqual(rows["r_brief"]["scenario"], "style")
        self.assertEqual(rows["r_plain"]["goal"], "只有顶层目标")
        self.assertEqual(rows["r_plain"]["images_used"], 2)
        self.assertAlmostEqual(rows["r_plain"]["cost_cny"], 0.24)


class ExecutorTest(BaseCase):
    def test_three_steps_success(self):
        order: list[str] = []

        def handler(name):
            def _run(_run, step, _artifacts):
                order.append(name)
                return StepResult(ok=True, note=f"{name} 完成", data={f"{name}_out": 1})
            return _run

        handlers = {"a": handler("a"), "b": handler("b"), "c": handler("c")}
        executor = Executor(self.run, self.store, handlers)
        state = executor.run(make_plan("a", "b", "c"))

        self.assertEqual(order, ["a", "b", "c"])
        self.assertEqual(state["status"], "done")
        self.assertEqual(state["cursor"], 3)
        self.assertEqual(state["artifacts"], {"a_out": 1, "b_out": 1, "c_out": 1})
        self.assertGreaterEqual(len(self.events()), 6)
        self.assertEqual(self.load_state()["status"], "done")

    def test_retry_once_then_success(self):
        calls = {"n": 0}

        def flaky(_run, _step, _artifacts):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("第一次超时")
            return StepResult(ok=True, note="第二次成功")

        handlers = {"ok": lambda *_: StepResult(), "flaky": flaky}
        state = Executor(self.run, self.store, handlers, max_retries=1).run(
            make_plan("ok", "flaky")
        )

        self.assertEqual(state["status"], "done")
        self.assertEqual(calls["n"], 2)
        self.assertEqual(state["plan"]["steps"][1]["attempts"], 2)
        self.assertEqual(state["plan"]["steps"][1]["status"], "done")
        self.assertIn("step_retry", [row["event"] for row in self.events()])

    def test_continuous_failure_stops_run(self):
        def broken(_run, _step, _artifacts):
            raise RuntimeError("一直失败")

        handlers = {"ok": lambda *_: StepResult(), "broken": broken}
        state = Executor(self.run, self.store, handlers, max_retries=1).run(
            make_plan("ok", "broken", "ok")
        )

        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["plan"]["steps"][1]["status"], "failed")
        self.assertEqual(state["plan"]["steps"][1]["attempts"], 2)
        self.assertEqual(state["plan"]["steps"][2]["status"], "pending")
        events = [row["event"] for row in self.events()]
        self.assertIn("step_failed", events)
        self.assertIn("run_failed", events)

    def test_pause_at_step_boundary(self):
        box: dict = {}
        executed: list[str] = []

        def first(_run, _step, _artifacts):
            executed.append("s1")
            box["executor"].pause()
            return StepResult()

        handlers = {"a": first, "b": lambda *_: (executed.append("s2"), StepResult())[1]}
        executor = Executor(self.run, self.store, handlers)
        box["executor"] = executor

        state = executor.run(make_plan("a", "b"))
        self.assertEqual(state["status"], "paused")
        self.assertEqual(executed, ["s1"])
        self.assertEqual(state["plan"]["steps"][1]["status"], "pending")
        self.assertIn("pause", [row["event"] for row in self.events()])

    def test_resume_skips_done_steps(self):
        box: dict = {}
        executed: list[str] = []

        def first(_run, _step, _artifacts):
            executed.append("s1")
            box["executor"].pause()
            return StepResult()

        handlers = {"a": first, "b": lambda *_: StepResult()}
        executor = Executor(self.run, self.store, handlers)
        box["executor"] = executor
        executor.run(make_plan("a", "b"))

        # 模拟进程重启：同一 store 新建执行器
        counts: list[str] = []

        def count_a(_run, _step, _artifacts):
            counts.append("a")
            return StepResult()

        handlers2 = {"a": count_a, "b": lambda *_: StepResult()}
        executor2 = Executor(self.run, self.store, handlers2)
        state = executor2.resume()

        self.assertEqual(state["status"], "done")
        self.assertEqual(counts, [])
        self.assertEqual(state["plan"]["steps"][0]["status"], "done")
        self.assertIn("resume", [row["event"] for row in self.events()])

    def test_resume_rejects_running_state_with_pending(self):
        self.seed_state(make_plan("a", "b"), status="running")
        executor = Executor(self.run, self.store, {"a": lambda *_: StepResult()})
        with self.assertRaises(ExecutorError) as ctx:
            executor.resume()
        self.assertIn("当前状态不可恢复", str(ctx.exception))

    def test_cancel_keeps_pending(self):
        box: dict = {}
        executed: list[str] = []

        def first(_run, _step, _artifacts):
            executed.append("s1")
            box["executor"].cancel()
            return StepResult()

        handlers = {"a": first, "b": lambda *_: StepResult()}
        executor = Executor(self.run, self.store, handlers)
        box["executor"] = executor

        state = executor.run(make_plan("a", "b"))
        self.assertEqual(state["status"], "cancelled")
        self.assertEqual(executed, ["s1"])
        self.assertEqual(state["plan"]["steps"][1]["status"], "pending")
        self.assertIn("cancel", [row["event"] for row in self.events()])

    def test_step_once_advances_one_step(self):
        plan = make_plan("a", "b", "c")
        self.seed_state(plan)
        called: list[str] = []
        handlers = {
            kind: (lambda kind: lambda *_: (called.append(kind), StepResult())[1])(kind)
            for kind in ("a", "b", "c")
        }
        executor = Executor(self.run, self.store, handlers)

        rows = [executor.step_once() for _ in range(4)]
        self.assertEqual([row["id"] for row in rows[:3]], ["s1", "s2", "s3"])
        self.assertIsNone(rows[3])
        self.assertEqual(called, ["a", "b", "c"])
        self.assertEqual(self.load_state()["status"], "done")

    def test_unknown_kind_fails_directly(self):
        executor = Executor(self.run, self.store, {})
        state = executor.run(make_plan("nope"))

        self.assertEqual(state["status"], "failed")
        step = state["plan"]["steps"][0]
        self.assertEqual(step["status"], "failed")
        self.assertIn("未注册的步骤类型", step["error"])
        self.assertIn("未注册的步骤类型", state["error"])
        self.assertEqual(step["attempts"], 1)

    def test_crash_leftover_running_is_reset(self):
        plan = make_plan("a", "b")
        self.seed_state(plan)
        state = self.load_state()
        state["plan"]["steps"][0]["status"] = "done"
        state["plan"]["steps"][1]["status"] = "running"
        self.store.save(state)

        calls: list[str] = []
        handlers = {"a": lambda *_: StepResult(), "b": lambda *_: (calls.append("b"), StepResult())[1]}
        executor = Executor(self.run, self.store, handlers)

        row = executor.step_once()
        self.assertEqual(row["id"], "s2")
        self.assertEqual(row["status"], "done")
        self.assertEqual(calls, ["b"])

    def test_budget_error_recorded_verbatim(self):
        def poor(_run, _step, _artifacts):
            raise gateway.BudgetExceeded("生图额度不足：上限 0 张，已用 0 张，剩余 0 张。")

        state = Executor(self.run, self.store, {"a": poor}, max_retries=0).run(make_plan("a"))
        self.assertEqual(state["status"], "failed")
        self.assertIn("额度", state["plan"]["steps"][0]["error"])

    def test_artifacts_flow_between_steps(self):
        seen: dict = {}

        def first(_run, _step, _artifacts):
            return StepResult(ok=True, data={"img_path": "a.png"})

        def second(_run, _step, artifacts):
            seen.update(artifacts)
            return StepResult(ok=True, data={"checked": True})

        state = Executor(self.run, self.store, {"a": first, "b": second}).run(
            make_plan("a", "b")
        )
        self.assertEqual(seen.get("img_path"), "a.png")
        self.assertTrue(state["artifacts"]["checked"])

    def test_status_returns_deep_copy(self):
        executor = Executor(self.run, self.store, {"a": lambda *_: StepResult(data={"x": 1})})
        executor.run(make_plan("a"))

        snapshot = executor.status()
        snapshot["artifacts"]["x"] = 999
        snapshot["status"] = "fake"
        self.assertEqual(executor.status()["artifacts"]["x"], 1)
        self.assertEqual(executor.status()["status"], "done")


class GatewayEnvTest(unittest.TestCase):
    def test_gateway_loads_dotenv_for_available_models(self):
        import importlib
        import os

        from agent import policy

        with patch.dict(os.environ, {}, clear=True):
            gateway_module = importlib.reload(gateway)
            available = policy.available_models()
            self.assertIsNotNone(gateway_module)
        self.assertTrue(available, "gateway 应通过 .env 补全环境变量，available_models 不应为空")


if __name__ == "__main__":
    unittest.main()
