"""执行器：按 Plan 顺序执行步骤，状态与事件全部落盘，可暂停 / 恢复 / 取消 / 重放。

边界：
- 不直接调模型，handler 内部自己调 modules.gateway；
- 每步结束都写 state.json（RunStore 是唯一写入者）；
- 同步实现，不引入线程/队列，A1 的 UI 再包后台线程。
"""

from __future__ import annotations

import copy
import time
from datetime import datetime
from typing import Callable

from agent.contracts import Plan, Step, StepResult
from agent.runs import RunStoreError
from modules.gateway import RunContext


class ExecutorError(Exception):
    """执行器异常：状态不可恢复、参数非法等，消息为中文。"""


StepHandler = Callable[[RunContext, Step, dict], StepResult]


class Executor:
    def __init__(
        self,
        run: RunContext,
        store,
        handlers: dict[str, StepHandler],
        *,
        max_retries: int = 1,
        state: dict | None = None,
    ):
        self.ctx = run
        self.store = store
        self.handlers = dict(handlers or {})
        self.max_retries = int(max_retries)
        self._pause_requested = False
        self._cancel_requested = False
        self._state = self._load_state(state)
        self._plan = Plan.from_dict(self._state.get("plan"))

    # ------------------------------------------------------------------
    # 状态
    # ------------------------------------------------------------------

    def _empty_state(self) -> dict:
        now = datetime.now().isoformat(timespec="seconds")
        return {
            "schema_version": 1,
            "run_id": self.ctx.run_id,
            "goal": self.ctx.goal,
            "brief": {
                "goal": self.ctx.goal,
                "scenario": "auto",
                "style_hint": "",
                "avoid": [],
            },
            "plan": {"steps": []},
            "status": "pending",
            "cursor": 0,
            "budget": self.ctx.budget.snapshot(),
            "mock": self.ctx.mock,
            "created_at": now,
            "updated_at": now,
            "artifacts": {},
            "error": "",
        }

    def _load_state(self, state: dict | None) -> dict:
        if state is not None:
            data = copy.deepcopy(state)
        else:
            try:
                data = self.store.load(self.ctx.run_id)
            except RunStoreError:
                data = self._empty_state()

        data.setdefault("schema_version", 1)
        data.setdefault("run_id", self.ctx.run_id)
        data.setdefault("goal", self.ctx.goal)
        brief = data.get("brief")
        if not isinstance(brief, dict) or not brief:
            data["brief"] = {
                "goal": data.get("goal", self.ctx.goal),
                "scenario": "auto",
                "style_hint": "",
                "avoid": [],
            }
        data.setdefault("plan", {"steps": []})
        data.setdefault("status", "pending")
        data.setdefault("cursor", 0)
        data.setdefault("artifacts", {})
        data.setdefault("error", "")
        data.setdefault("mock", self.ctx.mock)
        data.setdefault("created_at", datetime.now().isoformat(timespec="seconds"))

        saved = data.get("budget")
        if isinstance(saved, dict) and saved:
            self.ctx.budget.images_used = max(
                int(self.ctx.budget.images_used), int(saved.get("images_used", 0) or 0)
            )
            self.ctx.budget.cost_used_cny = max(
                float(self.ctx.budget.cost_used_cny), float(saved.get("cost_used_cny", 0) or 0)
            )
        data["budget"] = self.ctx.budget.snapshot()
        return data

    def _sync(self) -> dict:
        """把当前 Plan 与预算写回 state 并落盘，返回深拷贝。"""
        self._state["plan"] = self._plan.to_dict()
        self._state["budget"] = self.ctx.budget.snapshot()
        self.store.save(self._state)
        return copy.deepcopy(self._state)

    def _event(self, event: str, *, step: Step | None = None, status: str = "", error: str = "") -> None:
        self.store.append_event(
            self.ctx.run_id,
            {
                "event": event,
                "step_id": step.id if step is not None else "",
                "status": status or self._state.get("status", ""),
                "error": error,
            },
        )

    def status(self) -> dict:
        """只读快照（深拷贝），外部改不到内部。"""
        return copy.deepcopy(self._state)

    # ------------------------------------------------------------------
    # 主循环
    # ------------------------------------------------------------------

    def run(self, plan: Plan) -> dict:
        """跑到结束 / 暂停 / 取消 / 失败，返回 state 快照。"""
        self._plan = plan
        self._state["status"] = "running"
        self._state["error"] = ""
        self._state["cursor"] = 0
        self._sync()
        self._event("run_start", status="running")
        return self._drive()

    def _drive(self) -> dict:
        steps = self._plan.steps
        start = 0
        while start < len(steps) and steps[start].status in ("done", "skipped"):
            start += 1
        self._state["cursor"] = start

        for index in range(start, len(steps)):
            if self._pause_requested or self._cancel_requested:
                return self._finish_stop(index)
            step = steps[index]
            self._state["cursor"] = index
            if not self._run_step_with_retries(step):
                return copy.deepcopy(self._state)
            self._state["cursor"] = index + 1

        self._state["status"] = "done"
        self._state["cursor"] = len(steps)
        self._state["error"] = ""
        self._sync()
        self._event("run_done", status="done")
        return copy.deepcopy(self._state)

    def _finish_stop(self, index: int) -> dict:
        if self._pause_requested:
            self._pause_requested = False
            self._state["status"] = "paused"
            self._state["cursor"] = index
            self._sync()
            self._event("pause", status="paused")
        else:
            self._cancel_requested = False
            self._state["status"] = "cancelled"
            self._state["cursor"] = index
            self._sync()
            self._event("cancel", status="cancelled")
        return copy.deepcopy(self._state)

    # ------------------------------------------------------------------
    # 单步执行
    # ------------------------------------------------------------------

    def _mark_failed(self, step: Step, error: str) -> None:
        step.status = "failed"
        step.error = error
        self._state["status"] = "failed"
        self._state["error"] = error
        self._sync()
        self._event("step_failed", step=step, status="failed", error=error)
        self._event("run_failed", status="failed", error=error)

    def _run_step_with_retries(self, step: Step) -> bool:
        if step.kind not in self.handlers:
            step.status = "running"
            self._sync()
            self._event("step_start", step=step, status="running")
            step.attempts += 1
            self._mark_failed(step, f"未注册的步骤类型：{step.kind}")
            return False

        while True:
            step.attempts += 1
            ok, error = self._attempt_step(step)
            if ok:
                return True
            if step.attempts <= self.max_retries:
                step.status = "pending"
                step.error = error
                self._sync()
                self._event("step_retry", step=step, status="pending", error=error)
                continue
            self._mark_failed(step, error)
            return False

    def _attempt_step(self, step: Step) -> tuple[bool, str]:
        handler = self.handlers[step.kind]

        step.status = "running"
        step.error = ""
        self._state["status"] = "running"
        self._sync()
        self._event("step_start", step=step, status="running")

        started = time.time()
        try:
            result = handler(self.ctx, step, self._state.get("artifacts") or {})
        except Exception as exc:  # 含 BudgetExceeded，按普通失败处理，保留原文
            step.seconds = round(time.time() - started, 2)
            return False, str(exc)

        step.seconds = round(time.time() - started, 2)
        if result is None:
            result = StepResult()
        elif isinstance(result, dict):
            result = StepResult(ok=True, data=result)
        if not result.ok:
            return False, result.note or "步骤返回失败"

        step.status = "done"
        step.note = result.note or ""
        step.output = dict(result.data or {})
        step.error = ""
        self._state.setdefault("artifacts", {}).update(step.output)
        self._sync()
        self._event("step_done", step=step, status="done")
        return True, ""

    # ------------------------------------------------------------------
    # 暂停 / 恢复 / 取消 / 单步
    # ------------------------------------------------------------------

    def pause(self) -> dict:
        self._pause_requested = True
        return self.status()

    def resume(self) -> dict:
        try:
            state = self.store.load(self.ctx.run_id)
        except RunStoreError as exc:
            raise ExecutorError(f"当前状态不可恢复：{exc}")
        plan = Plan.from_dict(state.get("plan"))
        if state.get("status") != "paused" and plan.pending_steps():
            raise ExecutorError(f"当前状态不可恢复：{state.get('status', '')}")

        self._state = self._load_state(state)
        self._plan = Plan.from_dict(self._state.get("plan"))
        self._pause_requested = False
        self._cancel_requested = False
        if not self._plan.pending_steps():
            return self.status()

        self._state["status"] = "running"
        self._state["error"] = ""
        self._sync()
        self._event("resume", status="running")
        return self._drive()

    def cancel(self) -> dict:
        self._cancel_requested = True
        return self.status()

    def step_once(self) -> dict | None:
        """只跑下一个 pending / 崩溃残留 running 的步骤；没有则返回 None。"""
        target: tuple[int, Step] | None = None
        for index, step in enumerate(self._plan.steps):
            if step.status == "running":
                # 崩溃中断：先重置为 pending 再执行
                step.status = "pending"
                step.error = ""
                self._state["cursor"] = index
                self._sync()
                target = (index, step)
                break
            if step.status == "pending":
                target = (index, step)
                break
        if target is None:
            return None

        index, step = target
        self._state["status"] = "running"
        self._state["error"] = ""
        self._state["cursor"] = index
        self._sync()

        ok = self._run_step_with_retries(step)
        if ok:
            self._state["cursor"] = index + 1
            if self._plan.is_done():
                self._state["status"] = "done"
                self._state["cursor"] = len(self._plan.steps)
                self._sync()
                self._event("run_done", status="done")
            else:
                self._sync()
        return copy.deepcopy(step.to_dict())

