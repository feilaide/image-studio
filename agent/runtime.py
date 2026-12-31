"""单任务运行时：把 Brief → Plan → 生成 → 评审 → 重试 → 成品 串成一条闭环。

边界：
- 不接 UI；不直接出网，全部经 modules.gateway；
- 重试只在 style.transfer handler 内部发生，执行器 max_retries=0；
- runs_root / outputs_dir 可注入，测试不污染真实 runs/ 与 outputs/。
"""

from __future__ import annotations

import re
from pathlib import Path

from PIL import Image

from agent import critic, hotspot as hotspot_mod, moderation, planner, promptsmith, series_director, tools
from agent.brief import brief_summary, resolved_size, validate_brief
from agent.contracts import SCENARIOS, Brief, Plan, Step, StepResult
from agent.executor import Executor
from agent.runs import RunStore
from modules import color_adjust, gateway, style_lab, stylize as stylize_mod

BASE_DIR = Path(__file__).resolve().parent.parent


def build_render_prompt(style: str, sections: str, extra: str = "") -> str:
    """99 号：标准渲染口径 + 五段编译 + 补充（热点/重试建议）拼成最终提示词。

    替代旧的双档模板：主体保真 + 画风重译 + 背景/氛围按创意经营（创意画面已在 sections 里）。
    """
    head = stylize_mod.PROMPT_TEMPLATE_STANDARD.format(style=style or "目标风格", extra="").strip()
    parts = [head, str(sections or "").strip()]
    tail = str(extra or "").strip()
    if tail:
        parts.append("补充：" + tail)
    return "\n".join(part for part in parts if part)



class AgentRuntime:
    """一次单任务运行：持有 brief / plan / executor，对外给计划卡与 summary。"""

    def __init__(
        self,
        *,
        runs_root: Path | None = None,
        outputs_dir: Path | None = None,
        mock: bool | None = None,
        reviewer=None,
    ):
        self.runs_root = Path(runs_root) if runs_root is not None else None
        self.outputs_dir = Path(outputs_dir) if outputs_dir is not None else BASE_DIR / "outputs"
        self.mock = mock
        self.reviewer = reviewer

        self.brief: Brief | None = None
        self.plan: Plan | None = None
        self.executor: Executor | None = None
        self.run_ctx: gateway.RunContext | None = None
        self.store: RunStore | None = None
        # 失败步骤的产物不会写进 state.artifacts，这里留一份给 summary 用
        self._attempts: list[dict] = []
        self._verdict = None
        self._image = ""
        self._prompt_source = "rule"

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    @property
    def run_id(self) -> str:
        return self.run_ctx.run_id if self.run_ctx is not None else ""

    def prepare(self, brief: Brief, *, plan: Plan | None = None) -> dict:
        """校验 brief、排计划、建运行、装执行器，返回计划卡。"""
        validate_brief(brief)
        try:
            moderation.check_brief(brief)
        except moderation.ModerationError:
            moderation.log_block("brief", len(brief.goal or ""))
            raise
        plan_obj = plan if plan is not None else planner.plan(brief)

        run = gateway.new_run(
            brief.goal,
            max_images=brief.max_images,
            max_cost_cny=brief.budget_cny,
            max_seconds=brief.max_seconds,
            mock=self.mock,
            runs_root=self.runs_root,
        )
        store = RunStore(run.dir.parent)

        state = {
            "schema_version": 1,
            "run_id": run.run_id,
            "goal": run.goal,
            "brief": brief.to_dict(),
            "plan": {"steps": []},
            "status": "pending",
            "cursor": 0,
            "budget": run.budget.snapshot(),
            "mock": run.mock,
            "artifacts": {},
            "error": "",
        }
        store.save(state)

        handlers = {
            "style.transfer": self._handle_style,
            "style.element": self._handle_element,
            "workshop.compose": self._handle_compose,
            "color.adjust": self._handle_color,
            "meme.generate": self._handle_meme,
            "image.create": self._handle_create,
            "caption.draw": self._handle_caption,
            "series.render": self._handle_series,
            "critic": self._handle_critic,
            "deliver": self._handle_deliver,
        }
        # max_retries=0：重试由 style handler 内部管理，执行器不再整段重跑
        executor = Executor(run, store, handlers, max_retries=0, state=state)

        self.brief = brief
        self.plan = plan_obj
        self.executor = executor
        self.run_ctx = run
        self.store = store
        self._attempts = []
        self._verdict = None
        self._image = ""
        self._prompt_source = "rule"
        return self.plan_card()

    def plan_card(self) -> dict:
        """给 UI 的计划卡。"""
        if self.brief is None or self.plan is None or self.run_ctx is None:
            raise RuntimeError("还没有准备计划：请先 prepare(brief)")
        return {
            "run_id": self.run_ctx.run_id,
            "goal": self.brief.goal,
            "style": self.brief.style,
            "has_input": bool(self.brief.inputs),
            "summary": brief_summary(self.brief),
            # 105 号：画幅（规范键，空串=方图）与实际出图尺寸
            "aspect": self.brief.aspect,
            "size": resolved_size(self.brief),
            # 107 号：后期字幕（空 = 不加字）
            "caption": self.brief.caption,
            # 111 号：命中梗库时的梗要素卡（没有就是空 dict）
            "lore": dict((self.brief.extra or {}).get("lore") or {}),
            # 108 号：组图分镜摘要
            "shots": [
                {
                    "title": shot.get("title", ""),
                    "caption": shot.get("caption", ""),
                    "visual": str(shot.get("visual", ""))[:60],
                }
                for shot in (self.brief.shots or [])
            ],
            # 99 号：创意概念（作品名 / 一句话梗 / 画面要点），计划卡最前面展示
            "concept": dict((self.brief.extra or {}).get("concept") or {}),
            "steps": [
                {
                    "id": step.id,
                    "title": step.title,
                    "detail": step.detail,
                    "status": step.status,
                }
                for step in self.plan.steps
            ],
            "estimate": planner.estimate(self.plan),
            "budget": {
                "max_images": int(self.brief.max_images),
                "max_cost_cny": float(self.brief.budget_cny),
                "max_seconds": int(self.brief.max_seconds),
            },
            "mock": bool(self.run_ctx.mock),
        }

    def run(self, brief: Brief | None = None) -> dict:
        """跑完整闭环，返回 summary。"""
        if brief is not None:
            self.prepare(brief)
        elif self.executor is None:
            raise RuntimeError("还没有准备计划：请先 prepare(brief) 或 run(brief)")
        state = self.executor.run(self.plan)
        return self.summary(state)

    def status(self) -> dict:
        return self.summary()

    def pause(self) -> dict:
        self._require_executor()
        return self.summary(self.executor.pause())

    def resume(self) -> dict:
        self._require_executor()
        return self.summary(self.executor.resume())

    def cancel(self) -> dict:
        self._require_executor()
        return self.summary(self.executor.cancel())

    def _require_executor(self) -> None:
        if self.executor is None:
            raise RuntimeError("还没有准备计划：请先 prepare(brief)")

    # ------------------------------------------------------------------
    # summary
    # ------------------------------------------------------------------

    def summary(self, state: dict | None = None) -> dict:
        """统一展示结构；state 为空时读执行器快照。"""
        if state is None:
            state = self.executor.status() if self.executor is not None else {}

        brief_dict = state.get("brief") or {}
        brief = self.brief if self.brief is not None else (Brief.from_dict(brief_dict) if brief_dict else None)

        steps = [
            {
                "id": step.id,
                "kind": step.kind,
                "title": step.title,
                "status": step.status,
                "note": step.note,
                "seconds": float(step.seconds or 0),
                "error": step.error,
            }
            for step in Plan.from_dict(state.get("plan")).steps
        ]
        artifacts = state.get("artifacts") or {}
        budget = state.get("budget") or {}
        # 失败的 style 步不会把产物写进 state.artifacts，回退到运行时里留的那份
        attempts = artifacts.get("attempts") or self._attempts
        verdict = artifacts.get("verdict") or (self._verdict.to_dict() if self._verdict else {})

        prompt_source = str(getattr(self, "_prompt_source", "rule") or "rule")
        attempt_rows = []
        for row in attempts:
            item = dict(row)
            item.setdefault("prompt_source", prompt_source)
            attempt_rows.append(item)

        return {
            "run_id": state.get("run_id", self.run_id),
            "status": state.get("status", "pending"),
            "goal": state.get("goal", brief.goal if brief is not None else ""),
            "summary": brief_summary(brief) if brief is not None else "",
            # 99 号：不再有轻量/彻底 → summary 不再带 mode 字段
            "steps": steps,
            "final": str(artifacts.get("final") or ""),
            # 108 号：组图整组交付（单张时就是 [final]）
            "finals": [
                str(p)
                for p in (
                    artifacts.get("finals")
                    or ([artifacts["final"]] if artifacts.get("final") else [])
                )
            ],
            "shots": list(artifacts.get("shots") or []),
            # 119 号：组级体检结果（单张 / 无组图为空列表）
            "series_warnings": list(artifacts.get("series_warnings") or []),
            "compare": str(artifacts.get("compare") or ""),
            "verdict": dict(verdict),
            "attempts": attempt_rows,
            "images_used": int(budget.get("images_used", 0) or 0),
            "cost_used_cny": round(float(budget.get("cost_used_cny", 0.0) or 0.0), 4),
            "seconds": round(sum(item["seconds"] for item in steps), 2),
            "error": state.get("error", ""),
            "mock": bool(state.get("mock", False)),
            "prompt_source": prompt_source,
        }

    # ------------------------------------------------------------------
    # handlers
    # ------------------------------------------------------------------

    def _handle_style(self, ctx: gateway.RunContext, step: Step, artifacts: dict) -> StepResult:
        """生成 + 评审 + 重试，全部在一步内完成。"""
        params = step.params or {}
        brief = self.brief
        style = str(params.get("style") or (brief.style if brief else ""))
        extra = str(params.get("extra") or "")
        inputs = params.get("inputs") or (brief.inputs if brief else [])
        # 105 号：画幅/尺寸透传到出图（params 优先，其次按 brief 的画幅算）
        size = str(params.get("size") or (resolved_size(brief) if brief is not None else "2K"))
        rows: list[dict] = []

        # 用户原话在前，热点块在后；无热点时 extra 不变
        hotspot_block = hotspot_mod.to_prompt_block(
            params.get("hotspot") or (brief.hotspot if brief else {}),
            max_chars=100,
        )
        if hotspot_block:
            extra = (extra + "；" + hotspot_block)[:220]

        if brief is None or self.store is None:
            return StepResult(ok=False, note="运行时尚未准备 brief", data={"attempts": rows})
        if not inputs:
            return StepResult(ok=False, note="没有输入图", data={"attempts": rows})

        try:
            source = Image.open(inputs[0]).convert("RGB")
            style_prompt = style_lab.get_style_prompt(style)
            refs = tools.style_refs(style, 2)
        except Exception as exc:
            return StepResult(ok=False, note=str(exc), data={"attempts": rows})

        # 五段编译成正式 prompt；编译失败/为空时回退到原风格提示词
        compiled = promptsmith.compile_prompt(ctx, brief, style_prompt=style_prompt)
        sections = compiled.to_prompt() or style_prompt
        self._prompt_source = compiled.source

        max_attempts = max(1, min(3, int(brief.max_images), int(ctx.budget.remaining_images())))
        verdict = None
        path = None

        try:
            for attempt in range(1, max_attempts + 1):
                # 99 号：标准渲染口径 + 五段（含创意画面）+ 补充（热点 / 上一轮评审建议）拼成完整 prompt
                full_prompt = build_render_prompt(style, sections, extra)
                img = gateway.stylize(
                    ctx, source, style_prompt, extra="", style_refs=refs,
                    full_prompt=full_prompt, size=size,
                )
                path = self.store.artifact_path(ctx.run_id, f"attempt_{attempt}")
                img.convert("RGB").save(path, quality=95)

                verdict = critic.evaluate(ctx, path, brief, reviewer=self.reviewer)
                rows.append(
                    {
                        "attempt": attempt,
                        "image": str(path),
                        "passed": bool(verdict.passed),
                        "score": verdict.score,
                        "hard_fails": list(verdict.hard_fails),
                        "method": verdict.method,
                    }
                )
                # 失败步骤的产物不会进 state.artifacts，这里留一份给 summary
                self._attempts = rows
                self._verdict = verdict
                self._image = str(path)

                if verdict.passed:
                    return StepResult(
                        note=f"第 {attempt} 次通过（{verdict.method}）",
                        data={
                            "image": str(path),
                            "verdict": verdict.to_dict(),
                            "attempts": rows,
                        },
                    )

                if critic.should_retry(verdict, images_left=ctx.budget.remaining_images()):
                    # 追加建议，不覆盖用户原话
                    extra = (extra + "；" + critic.retry_note(verdict))[:120]
                    continue

                return StepResult(
                    ok=False,
                    note="评审未通过：" + ("、".join(critic.hard_fail_labels(verdict)) or "未达通过线"),
                    data={
                        "image": str(path),
                        "verdict": verdict.to_dict(),
                        "attempts": rows,
                    },
                )
        except Exception as exc:
            # 含 BudgetExceeded：不抛到执行器外面
            return StepResult(ok=False, note=str(exc), data={"attempts": rows})

        data = {"attempts": rows}
        if path is not None:
            data["image"] = str(path)
        if verdict is not None:
            data["verdict"] = verdict.to_dict()
        return StepResult(ok=False, note="达到最大尝试次数仍未通过", data=data)

    def _handle_compose(self, ctx: gateway.RunContext, step: Step, artifacts: dict) -> StepResult:
        """工坊合成（单方案）：一次生成、一次评审，不重试。"""
        params = step.params or {}
        brief = self.brief
        rows: list[dict] = []

        if brief is None or self.store is None:
            return StepResult(ok=False, note="运行时尚未准备 brief", data={"attempts": rows})

        try:
            body = str(params.get("prompt") or brief.goal).strip()
            inputs = params.get("inputs") or brief.inputs
            style = str(params.get("style") or brief.style or "")
            size = str(params.get("size") or brief.output_size or "2K")

            style_prompt = ""
            if style:
                try:
                    style_prompt = style_lab.get_style_prompt(style) or ""
                except Exception:
                    style_prompt = ""

            compiled = promptsmith.compile_prompt(ctx, brief, extra=body, style_prompt=style_prompt)
            prompt = compiled.to_prompt()
            self._prompt_source = compiled.source
            if not prompt:  # 兜底：编译为空时用原字符串模板
                prompt = body + (f"\n整体风格：{style}" if style else "")

            if not inputs:
                return StepResult(ok=False, note="没有输入图", data={"attempts": rows})

            refs = [Image.open(str(item)).convert("RGB") for item in inputs]
            image = gateway.generate(ctx, prompt, refs=refs, size=size, task="workshop.compose")
            path = self.store.artifact_path(ctx.run_id, "compose")
            image.convert("RGB").save(path, quality=95)

            verdict = critic.evaluate(ctx, path, brief, reviewer=self.reviewer)
            rows.append(
                {
                    "attempt": 1,
                    "image": str(path),
                    "passed": bool(verdict.passed),
                    "score": verdict.score,
                    "hard_fails": list(verdict.hard_fails),
                    "method": verdict.method,
                }
            )
            self._attempts = rows
            self._verdict = verdict
            self._image = str(path)

            if verdict.passed:
                return StepResult(
                    note=f"合成完成（{verdict.method}）",
                    data={"image": str(path), "verdict": verdict.to_dict(), "attempts": rows},
                )
            return StepResult(
                ok=False,
                note="评审未通过：" + ("、".join(critic.hard_fail_labels(verdict)) or "未达通过线"),
                data={"image": str(path), "verdict": verdict.to_dict(), "attempts": rows},
            )
        except Exception as exc:
            # 含 BudgetExceeded：不抛到执行器外面
            return StepResult(ok=False, note=str(exc), data={"attempts": rows})

    def _handle_element(self, ctx: gateway.RunContext, step: Step, artifacts: dict) -> StepResult:
        """元素风格化：单张参考图重绘成指定画风，不承诺透明底。"""
        params = step.params or {}
        brief = self.brief
        rows: list[dict] = []

        if brief is None or self.store is None:
            return StepResult(ok=False, note="运行时尚未准备 brief", data={"attempts": rows})

        inputs = params.get("inputs") or brief.inputs
        if not inputs:
            return StepResult(ok=False, note="没有输入图", data={"attempts": rows})

        style = str(params.get("style") or brief.style or "").strip()
        if not style:
            try:
                items = style_lab.list_styles()
                style = str(items[0].get("name") or "") if items else ""
            except Exception:
                style = ""
        if not style:
            style = "3D皮克斯"

        style_prompt = ""
        try:
            style_prompt = style_lab.get_style_prompt(style) or ""
        except Exception:
            style_prompt = ""

        size = str(params.get("size") or brief.output_size or "1K")
        extra_text = str(params.get("extra") or (brief.extra or {}).get("extra_text") or "").strip()

        compiled = promptsmith.compile_prompt(ctx, brief, extra=extra_text, style_prompt=style_prompt)
        prompt = compiled.to_prompt()
        self._prompt_source = compiled.source
        if not prompt:  # 兜底：编译为空时用原字符串模板
            prompt = (
                f"把参考图里的元素/角色重绘为「{style}」风格：\n"
                "- 保留原有造型、配色和辨识特征，不要换主体、不要增加多余角色；\n"
                "- 只画一个主体，干净浅色背景，不需要文字；\n"
                f"- 风格要求：{style_prompt[:300]}"
            )

        try:
            refs = [Image.open(str(inputs[0])).convert("RGB")]
            image = gateway.generate(ctx, prompt, refs=refs, size=size, task="style.element")
            path = self.store.artifact_path(ctx.run_id, "element")
            image.convert("RGB").save(path, quality=95)

            verdict = critic.evaluate(ctx, path, brief, reviewer=self.reviewer)
            rows.append(
                {
                    "attempt": 1,
                    "image": str(path),
                    "passed": bool(verdict.passed),
                    "score": verdict.score,
                    "hard_fails": list(verdict.hard_fails),
                    "method": verdict.method,
                }
            )
            self._attempts = rows
            self._verdict = verdict
            self._image = str(path)

            data = {
                "image": str(path),
                "verdict": verdict.to_dict(),
                "attempts": rows,
                "style": style,
            }
            if verdict.passed:
                return StepResult(note=f"元素换风格完成（{verdict.method}）", data=data)
            return StepResult(
                ok=False,
                note="评审未通过：" + ("、".join(critic.hard_fail_labels(verdict)) or "未达通过线"),
                data=data,
            )
        except Exception as exc:
            return StepResult(ok=False, note=str(exc), data={"attempts": rows})

    def _handle_color(self, ctx: gateway.RunContext, step: Step, artifacts: dict) -> StepResult:
        """本地 PIL 调色：0 API、0 成本、images_used 不变。"""
        params = step.params or {}
        brief = self.brief
        rows: list[dict] = []

        if brief is None or self.store is None:
            return StepResult(ok=False, note="运行时尚未准备 brief", data={"attempts": rows})

        inputs = params.get("inputs") or brief.inputs
        if not inputs:
            return StepResult(ok=False, note="没有输入图", data={"attempts": rows})

        try:
            source = Image.open(str(inputs[0])).convert("RGB")
            adjustments = params.get("params") or {}
            image = color_adjust.adjust(source, **adjustments)
            path = self.store.artifact_path(ctx.run_id, "color")
            image.convert("RGB").save(path, quality=95)
        except Exception as exc:
            return StepResult(ok=False, note=f"调色失败：{exc}", data={"attempts": rows})

        verdict = critic.evaluate(ctx, path, brief, reviewer=self.reviewer)
        rows.append(
            {
                "attempt": 1,
                "image": str(path),
                "passed": bool(verdict.passed),
                "score": verdict.score,
                "hard_fails": list(verdict.hard_fails),
                "method": verdict.method,
            }
        )
        self._attempts = rows
        self._verdict = verdict
        self._image = str(path)

        if verdict.passed:
            return StepResult(
                note=f"调色完成（{verdict.method}）",
                data={"image": str(path), "verdict": verdict.to_dict(), "attempts": rows},
            )
        return StepResult(
            ok=False,
            note="评审未通过：" + ("、".join(critic.hard_fail_labels(verdict)) or "未达通过线"),
            data={"image": str(path), "verdict": verdict.to_dict(), "attempts": rows},
        )

    def _handle_meme(self, ctx: gateway.RunContext, step: Step, artifacts: dict) -> StepResult:
        """梗图：0–2 张参考图，meme_single 拼 prompt，走 meme.generate 任务。"""
        params = step.params or {}
        brief = self.brief
        rows: list[dict] = []

        if brief is None or self.store is None:
            return StepResult(ok=False, note="运行时尚未准备 brief", data={"attempts": rows})

        # 106 号：梗图允许 0 张参考图（纯文字梗图），不再直接判失败
        inputs = params.get("inputs") or brief.inputs
        extra_text = str((brief.extra or {}).get("extra_text") or "")
        size = str(params.get("size") or brief.output_size or "2K")

        style = str(brief.style or "").strip()
        style_prompt = ""
        if style:
            try:
                style_prompt = style_lab.get_style_prompt(style) or ""
            except Exception:
                style_prompt = ""

        compiled = promptsmith.compile_prompt(ctx, brief, extra=extra_text, style_prompt=style_prompt)
        prompt = compiled.to_prompt()
        self._prompt_source = compiled.source
        if not prompt:  # 兜底：编译为空时用原字符串模板
            prompt = brief.goal + (f"\n补充：{extra_text}" if extra_text else "")

        try:
            refs = [Image.open(str(item)).convert("RGB") for item in inputs[:2]] if inputs else None
            image = gateway.generate(ctx, prompt, refs=refs, size=size, task="meme.generate")
            path = self.store.artifact_path(ctx.run_id, "meme")
            image.convert("RGB").save(path, quality=95)

            verdict = critic.evaluate(ctx, path, brief, reviewer=self.reviewer)
            rows.append(
                {
                    "attempt": 1,
                    "image": str(path),
                    "passed": bool(verdict.passed),
                    "score": verdict.score,
                    "hard_fails": list(verdict.hard_fails),
                    "method": verdict.method,
                }
            )
            self._attempts = rows
            self._verdict = verdict
            self._image = str(path)

            if verdict.passed:
                return StepResult(
                    note=f"梗图完成（{verdict.method}）",
                    data={"image": str(path), "verdict": verdict.to_dict(), "attempts": rows},
                )
            return StepResult(
                ok=False,
                note="评审未通过：" + ("、".join(critic.hard_fail_labels(verdict)) or "未达通过线"),
                data={"image": str(path), "verdict": verdict.to_dict(), "attempts": rows},
            )
        except Exception as exc:
            return StepResult(ok=False, note=str(exc), data={"attempts": rows})

    def _handle_create(self, ctx: gateway.RunContext, step: Step, artifacts: dict) -> StepResult:
        """106 号：自由创作——0~3 张参考图，风格可空，纯文字也能出图。"""
        params = step.params or {}
        brief = self.brief
        rows: list[dict] = []

        if brief is None or self.store is None:
            return StepResult(ok=False, note="运行时尚未准备 brief", data={"attempts": rows})

        inputs = params.get("inputs") or brief.inputs
        body = str(params.get("prompt") or brief.goal).strip()
        # 自由创作没有原图可比，描述必须进提示词：extra 为空就用 goal 顶上
        extra_text = str((brief.extra or {}).get("extra_text") or "").strip() or body
        size = str(params.get("size") or resolved_size(brief))

        style = str(params.get("style") or brief.style or "").strip()
        style_prompt = ""
        if style:
            try:
                style_prompt = style_lab.get_style_prompt(style) or ""
            except Exception:
                style_prompt = ""

        compiled = promptsmith.compile_prompt(ctx, brief, extra=extra_text, style_prompt=style_prompt)
        prompt = compiled.to_prompt()
        self._prompt_source = compiled.source
        if not prompt:  # 兜底：编译为空时用原字符串模板
            body = str(params.get("prompt") or brief.goal)
            prompt = body + (f"\n补充：{extra_text}" if extra_text else "")

        try:
            refs = [Image.open(str(item)).convert("RGB") for item in inputs[:3]] if inputs else None
            image = gateway.generate(ctx, prompt, refs=refs, size=size, task="image.create")
            path = self.store.artifact_path(ctx.run_id, "create")
            image.convert("RGB").save(path, quality=95)

            verdict = critic.evaluate(ctx, path, brief, reviewer=self.reviewer)
            rows.append(
                {
                    "attempt": 1,
                    "image": str(path),
                    "passed": bool(verdict.passed),
                    "score": verdict.score,
                    "hard_fails": list(verdict.hard_fails),
                    "method": verdict.method,
                }
            )
            self._attempts = rows
            self._verdict = verdict
            self._image = str(path)

            if verdict.passed:
                return StepResult(
                    note=f"创作完成（{verdict.method}）",
                    data={"image": str(path), "verdict": verdict.to_dict(), "attempts": rows},
                )
            return StepResult(
                ok=False,
                note="评审未通过：" + ("、".join(critic.hard_fail_labels(verdict)) or "未达通过线"),
                data={"image": str(path), "verdict": verdict.to_dict(), "attempts": rows},
            )
        except Exception as exc:
            return StepResult(ok=False, note=str(exc), data={"attempts": rows})

    def _handle_caption(self, ctx: gateway.RunContext, step: Step, artifacts: dict) -> StepResult:
        """107 号：把字幕后期叠到成品上（纯本地 PIL，零网络零成本）。

        返回 `{"image": 新路径}`，执行器会把它并进 artifacts，
        后面的 critic / deliver 自动改用叠字后的图。
        """
        params = step.params or {}
        image_path = artifacts.get("image")
        text = str(params.get("text") or "").strip()
        style = str(params.get("style") or "subtitle").strip() or "subtitle"

        if self.store is None:
            return StepResult(ok=False, note="运行时尚未准备 brief")
        if not image_path or not Path(str(image_path)).is_file():
            return StepResult(ok=False, note="没有可叠字幕的成品")
        if not text:
            return StepResult(note="没有字幕文字，跳过")

        try:
            from modules import caption as caption_mod

            img = Image.open(str(image_path)).convert("RGB")
            out = caption_mod.draw_caption(img, text, style=style)
            path = self.store.artifact_path(ctx.run_id, "captioned")
            out.convert("RGB").save(path, quality=95)
        except Exception as exc:
            return StepResult(ok=False, note=f"叠字幕失败：{exc}")

        return StepResult(
            note=f"已叠字幕：「{text[:14]}」",
            data={"image": str(path), "caption_image": str(path), "caption": text},
        )

    def _handle_series(self, ctx: gateway.RunContext, step: Step, artifacts: dict) -> StepResult:
        """108 号：组图——逐张生成（可带每张自己的字幕），单张失败不中断整组。"""
        params = step.params or {}
        brief = self.brief
        rows: list[dict] = []

        if brief is None or self.store is None:
            return StepResult(ok=False, note="运行时尚未准备 brief", data={"attempts": rows})

        shots = [dict(item) for item in (params.get("shots") or [])]
        inputs = params.get("inputs") or brief.inputs
        style = str(params.get("style") or brief.style or "")
        size = str(params.get("size") or resolved_size(brief))
        task = planner.SCENARIO_TO_FUNCTION.get(brief.scenario, "") or "style.transfer"

        try:
            refs = [Image.open(str(p)).convert("RGB") for p in inputs[:3]] if inputs else None
        except Exception as exc:
            return StepResult(ok=False, note=f"参考图打不开：{exc}", data={"attempts": rows})

        # 每组共享的 brief 去掉整组概念与梗卡，避免把同一段「创意画面 / 画面要有」塞进每一张
        sub = Brief.from_dict(brief.to_dict())
        sub.extra = {
            k: v for k, v in (brief.extra or {}).items() if k not in ("concept", "lore")
        }

        for index, shot in enumerate(shots, start=1):
            try:
                visual = str(shot.get("visual") or "").strip()
                # 117 号：整组风格锁放最前（整组同一条，保证三张像一套）
                shot_extra = "；".join(
                    part
                    for part in (
                        str(shot.get("style_lock") or "").strip(),
                        visual,
                        str(shot.get("extra") or "").strip(),
                    )
                    if part
                )
                shot_style = str(shot.get("style") or style or "").strip()
                style_prompt = ""
                if shot_style:
                    try:
                        style_prompt = style_lab.get_style_prompt(shot_style) or ""
                    except Exception:
                        style_prompt = ""

                compiled = promptsmith.compile_prompt(
                    ctx, sub, extra=shot_extra, style_prompt=style_prompt
                )
                prompt = compiled.to_prompt() or shot_extra
                self._prompt_source = compiled.source

                image = gateway.generate(
                    ctx,
                    prompt,
                    refs=refs,
                    # 117 号：整组强制同一 size（shot 自带的 size 不再生效）
                    size=str(size or "2K"),
                    task=task,
                )
                path = self.store.artifact_path(ctx.run_id, f"shot_{index}")
                image = image.convert("RGB")
                caption_style = str(shot.get("caption_style") or "subtitle")
                raw_path = path
                caption = str(shot.get("caption") or "").strip()
                if caption:
                    from modules import caption as caption_mod

                    raw_path = self.store.artifact_path(ctx.run_id, f"shot_{index}_raw")
                    image.save(raw_path, quality=95)  # 113 号：先留一张没字的底图，「改字幕」从它重叠
                    image = caption_mod.draw_caption(image, caption, style=caption_style)
                image.save(path, quality=95)

                # 112 号：逐张评审用「本张分镜」的 brief，整组 brief 不动
                shot_brief = Brief.from_dict(brief.to_dict())
                base_goal = str(brief.goal or "").strip() or str(
                    (brief.extra or {}).get("raw") or ""
                ).strip()
                shot_title = str(shot.get("title") or "").strip()
                shot_brief.goal = f"{base_goal}；本张分镜：{shot_title}——{visual}".strip("；")
                shot_brief.caption = caption
                shot_brief.caption_style = str(shot.get("caption_style") or "subtitle")
                shot_brief.wants_text = bool(caption)
                shot_extra = {
                    k: v for k, v in (brief.extra or {}).items() if k != "concept"
                }
                shot_extra["shot"] = {
                    "index": index,
                    "total": len(shots),
                    "title": shot_title,
                    "visual": visual,
                    "caption": caption,
                }
                shot_brief.extra = shot_extra

                verdict = critic.evaluate(ctx, path, shot_brief, reviewer=self.reviewer)
                rows.append(
                    {
                        "attempt": index,
                        "shot": index,
                        "title": str(shot.get("title") or ""),
                        "caption": caption,
                        "caption_style": caption_style,
                        "raw": str(raw_path),
                        "image": str(path),
                        "passed": bool(verdict.passed),
                        "score": verdict.score,
                        "hard_fails": list(verdict.hard_fails),
                        "method": verdict.method,
                    }
                )
            except Exception as exc:
                rows.append(
                    {
                        "attempt": index,
                        "shot": index,
                        "title": str(shot.get("title") or ""),
                        "image": "",
                        "passed": False,
                        "error": str(exc),
                    }
                )

        self._attempts = rows
        images = [row["image"] for row in rows if row.get("image")]
        if not images:
            first_error = next((row.get("error") for row in rows if row.get("error")), "")
            return StepResult(
                ok=False,
                note="组图一张都没出成：" + str(first_error),
                data={"attempts": rows, "shots": rows},
            )

        done_rows = [row for row in rows if row.get("image")]
        scores = [row["score"] for row in done_rows if row.get("score") is not None]
        hard_fails: list[str] = []
        for row in done_rows:
            for item in row.get("hard_fails") or []:
                if item not in hard_fails:
                    hard_fails.append(item)
        aggregate = {
            "passed": all(bool(row.get("passed")) for row in done_rows),
            "score": round(sum(scores) / len(scores), 1) if scores else None,
            "hard_fails": hard_fails,
            "reasons": [],
            "suggestions": [],
            "details": {},
            "method": "series",
        }
        # 119 号：组级体检（画幅统一 / 未过审 / 没出成），提醒用户要不要单独补某张
        warnings = series_director.lint_series(rows)
        aggregate["details"]["series_warnings"] = warnings
        return StepResult(
            note=f"组图 {len(images)}/{len(shots)} 张完成",
            data={
                "images": images,
                "shots": rows,
                "attempts": rows,
                "image": images[0],
                "verdict": aggregate,
                "series_warnings": warnings,
            },
        )

    def _handle_critic(self, ctx: gateway.RunContext, step: Step, artifacts: dict) -> StepResult:
        """记录评审结论，不再调用模型。"""
        payload = artifacts.get("verdict")
        image_path = str(artifacts.get("image") or "")
        caption_image = str(artifacts.get("caption_image") or "")
        # 107 号：成品叠过字幕就重新评一次——别拿叠字前的结论给叠字后的成品
        if caption_image and caption_image == image_path and self.brief is not None:
            verdict = critic.evaluate(
                ctx, caption_image, self.brief, reviewer=self.reviewer
            )
            self._verdict = verdict
            payload = verdict.to_dict()
            if not verdict.passed:
                labels = critic.hard_fail_labels(verdict)
                return StepResult(
                    ok=False,
                    note="评审未通过：" + ("、".join(labels) or "未达通过线"),
                    data={"verdict": payload},
                )
            note = (
                f"评审通过（{verdict.score} 分）"
                if verdict.score is not None
                else "本地体检通过（未做画面评审）"
            )
            return StepResult(
                note=note,
                data={"verdict": payload, "reviewed": verdict.method in ("vlm", "injected")},
            )

        if not isinstance(payload, dict) or not payload:
            return StepResult(ok=False, note="缺少评审记录")

        verdict = critic.CriticVerdict.from_dict(payload)
        if verdict.passed:
            if verdict.score is not None:
                note = f"评审通过（{verdict.score} 分）"
            else:
                note = "本地体检通过（未做画面评审）"
            return StepResult(
                note=note,
                data={"reviewed": verdict.method in ("vlm", "injected")},
            )

        labels = critic.hard_fail_labels(verdict)
        return StepResult(ok=False, note="评审未通过：" + ("、".join(labels) or "未达通过线"))

    def _handle_deliver(self, ctx: gateway.RunContext, step: Step, artifacts: dict) -> StepResult:
        """成品落 outputs/，并尽量生成原图/成品对照。

        104 号：mock 运行的成品落 outputs/_mock/，不进作品库（作品库只扫顶层文件）。
        """
        image_path = artifacts.get("image")
        if not image_path or not Path(str(image_path)).is_file():
            return StepResult(ok=False, note="没有可保存的成品")

        self._require_executor()
        brief = self.brief
        if brief is not None:
            label = brief.style or SCENARIOS.get(brief.scenario, "") or "作品"
        else:
            label = "作品"
        safe_style = re.sub(r'[\\/:*?"<>|\s]+', "_", label).strip("_") or "作品"

        # 108 号：组图一次交付多张；没有 images 就走原来的单张分支
        series = [
            str(p) for p in (artifacts.get("images") or []) if p and Path(str(p)).is_file()
        ]
        try:
            # 104：演练模式单独放 _mock/，作品库扫不到；真实模式路径不变
            target_dir = self.outputs_dir / "_mock" if ctx.mock else self.outputs_dir
            target_dir.mkdir(parents=True, exist_ok=True)
            if series:
                finals = []
                for index, src in enumerate(series, start=1):
                    dest = target_dir / f"agent_{ctx.run_id}_{safe_style}_{index:02d}.jpg"
                    Image.open(src).convert("RGB").save(dest, quality=95)
                    finals.append(str(dest))
                image = Image.open(series[0]).convert("RGB")
                note = f"已保存 {len(finals)} 张：{Path(finals[0]).name} 等"
            else:
                final = target_dir / f"agent_{ctx.run_id}_{safe_style}.jpg"
                image = Image.open(str(image_path)).convert("RGB")
                image.save(final, quality=95)
                finals = [str(final)]
                note = f"已保存：{final.name}"
        except Exception as exc:
            return StepResult(ok=False, note=f"成品保存失败：{exc}")

        compare = ""
        try:
            source = None
            if brief is not None and brief.inputs:
                source = Image.open(brief.inputs[0]).convert("RGB")
            if source is not None:
                compare_path = self.store.artifact_path(ctx.run_id, "compare")
                tools.save_compare(
                    source,
                    image,
                    compare_path,
                    title="Image Studio · Agent",
                    left="原图",
                    right=label,
                )
                compare = str(compare_path)
        except Exception as exc:
            # 对照图失败不阻断成品
            note += f"（对照图生成失败：{exc}）"

        return StepResult(
            note=note,
            data={
                "final": finals[0],
                "finals": finals,
                "compare": compare,
                "image": str(image_path),
            },
        )
