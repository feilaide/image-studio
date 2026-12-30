# 108 — 组图（series）：一次 run 出 2–4 张分镜图 + 整组交付（`Brief.shots` / `series.render`）

> 用户原话：「**每个描述可以生成组图（几张一起的创作形式，更好的贴近用户需求）**」——某音发图文、评论区晒图都要「一套」。
> 现在 runtime 一个 run 只产一张成品（`artifacts["image"]` 单路径、`_handle_deliver` 只存 `agent_{run_id}_{style}.jpg`）。
> 本任务只做**执行底座**：`Brief.shots` 契约 → planner 生成 `series.render` 步骤 → runtime 逐张生成（可带每张自己的字幕）→ 整组交付 `finals`。
> **组图的分镜/字幕由谁写**（套图导演 / 梗研究）是 109+ 的事，本任务不做；对话/表单/auto 的组图入口也不在本次（只保证 Brief 里给了 shots 就能跑）。
> 依赖 105（画幅/size）、106（create 场景）、107（caption 能力）先落地。全部 mock / 单测，不真调 API。

---

## 0. 事实锚点

- `agent/contracts.py::Brief`：105 加过 `aspect`，107 加过 `caption` / `caption_style`。
- `agent/brief.py::validate_brief`：`len(shots)` 相关校验要加在这；`brief_summary`。
- `agent/planner.py::plan` 现在返回 `[image_step, critic_step, deliver_step]`；`estimate()` 逐 step 累加（`spec = policy.CAPABILITIES.get(step.kind)`，`IMAGE_KINDS` 里的才计数）。
- `agent/runtime.py`：`AgentRuntime.run()` → `executor.run(plan)`；step handler 返回 `StepResult.data` 会被 `artifacts.update(...)`；`_handle_deliver`（627 行）只认 `artifacts["image"]`，mock 落 `outputs/_mock/`（104 号）；`summary()`（195 行）返回 `final/compare/verdict/attempts/...`。
- `agent/ui.py::gallery_paths(summary)`（749 行）遍历 `summary["attempts"]` 的 `image`；`format_summary`（698 行）取 `summary["final"]` 的文件名。
- `modules/gateway.py::generate(ctx, prompt, refs=None, size="2K", *, task="style.transfer")` 已支持多 provider 路由；`image_providers` seedream 支持多参考图（≤14）。
- `agent/promptsmith.py::compile_prompt(run, brief, *, extra="", style_prompt="", chat_fn=None)`：`extra` 会进「补充：…」；`brief.extra["concept"]["visual"]` 会进构图（注意：组图时这会把整组的 concept.visual 塞到每一张里——见 §3 的处理）。
- `modules/caption.py::draw_caption(img, text, style="subtitle")` 可对单张叠字。
- `agent/critic.py::evaluate(run, image_path, brief, *, reviewer=None)`。

---

## 1. 契约：`Brief.shots`

- `agent/contracts.py::Brief` 加：
  ```python
  shots: list[dict] = field(default_factory=list)  # 组图分镜：[{title?, visual, caption?, caption_style?, extra?, style?, size?}]
  ```
- `agent/brief.py`：
  - `SHOT_LIMITS = (2, 4)`（本次组图 2–4 张，与单次 `max_images ≤ 4` 对齐）；
  - `normalize_shots(shots) -> list[dict]`：只留 dict；`title`≤12、`visual` 必填（strip 后 ≤400）、`caption`≤60、`caption_style` 非法回 `"subtitle"`、`extra`≤200、`style`/`size` 原样 strip；**`visual` 为空 → `raise BriefError(f"组图第 {i} 张缺少画面描述（visual）")`**；
  - `validate_brief`：`brief.shots = normalize_shots(brief.shots)`；`shots` 非空时：`len(shots)` 必须在 2–4（`raise BriefError(f"组图需要 2–4 张，当前 {n} 张")`）；`len(shots) > brief.max_images` → `raise BriefError(f"组图 {n} 张超过本次张数上限 {brief.max_images}（请调大 max_images）")`；
  - `brief_summary`：有 shots 时末尾追加 `f"｜组图 {len(shots)} 张"`（无 shots 输出不变）。

## 2. 计划器：`series.render` 步骤

- `agent/planner.py`：
  - 常量 `SERIES_SCENARIOS = ("style", "meme", "create")`；
  - `plan(brief)`：`validate_brief(brief)` 之后、造 `image_step` 之前，若 `len(brief.shots) >= 2`：
    - `brief.scenario` 不在 `SERIES_SCENARIOS` → `raise PlannerError("组图暂只支持 风格化 / 梗图 / 自由创作 三个场景")`；
    - 仍照旧 `capabilities.require(function_id)` + `SUPPORTED_FUNCTIONS` 检查；
    - 造一个 step 并直接返回 `Plan(steps=[series_step, _deliver_step()])`（**没有独立 critic 步**：组图每张的评审在 handler 里做）：
      ```python
      shots = [dict(s) for s in brief.shots]
      step = Step(
          id="series", kind="series.render",
          title=f"组图「{_clip(brief.goal, 16)}」·{len(shots)} 张",
          detail=" / ".join(f"{i}.{_clip(s.get('title') or s.get('visual') or '', 10)}" for i, s in enumerate(shots, 1)),
          params={
              "shots": shots, "inputs": list(brief.inputs), "style": brief.style,
              "size": resolved_size(brief), "extra": str((brief.extra or {}).get("extra_text") or ""),
              "hard_requirements": list(brief.hard_requirements),
              "hotspot": dict(brief.hotspot or {}),
          },
      )
      return Plan(steps=[step, _deliver_step()])
      ```
  - `estimate(plan_obj)`：加特判 `step.kind == "series.render"`：`n = max(1, len(step.params.get("shots") or []))`；`images += n`；`cost += n * policy.MODELS["seedream-4.0"].unit_cost_cny`；`low/high` 用 `policy.CAPABILITIES.get(<scenario function>的 spec>)` 的 `latency_s` 乘 n，拿不到就用 `(20 * n, 90 * n)`。非 series 步骤逻辑不动。
  - 注意 `policy.CAPABILITIES` 里**不要**加 `series.render`（否则 `capabilities.rows()` 变成 11 项、`test_rows_ten` 又会挂）；它只是 runtime 的 step kind。

## 3. 运行时：`_handle_series` + 整组交付

- `agent/runtime.py`：handlers 加 `"series.render": self._handle_series`。实现要点：
  1. 从 `step.params` 取 `shots / inputs / style / size / extra / hotspot`；
  2. 公共参考图：`refs = [Image.open(str(p)).convert("RGB") for p in inputs[:3]] if inputs else None`；`task = planner.SCENARIO_TO_FUNCTION.get(brief.scenario, "")`（`style.transfer` / `meme.generate` / `image.create`）；
  3. 逐张（`for i, shot in enumerate(shots, 1)`，整体 try 包住单张，**单张失败不中断整组**）：
     - `visual = str(shot.get("visual") or "").strip()`；`shot_extra = "；".join(x for x in (visual, str(shot.get("extra") or "").strip()) if x)`；
     - `shot_style = str(shot.get("style") or style or "").strip()`；`style_prompt` 取 `style_lab.get_style_prompt(shot_style)`（try/except，空就 `""`）；
     - **每张的 prompt 不要吃整组的 `concept.visual`**：临时造一个浅拷贝 brief（`Brief.from_dict(brief.to_dict())`）并 `sub.extra = {k: v for k, v in (brief.extra or {}).items() if k != "concept"}`，再 `promptsmith.compile_prompt(ctx, sub, extra=shot_extra, style_prompt=style_prompt)` → `prompt = compiled.to_prompt() or shot_extra`；
     - `img = gateway.generate(ctx, prompt, refs=refs, size=str(shot.get("size") or size or "2K"), task=task)`；
     - `img.convert("RGB").save(store.artifact_path(ctx.run_id, f"shot_{i}"), quality=95)`；
     - `cap = str(shot.get("caption") or "").strip()`：有就 `img = caption.draw_caption(img, cap, style=str(shot.get("caption_style") or "subtitle"))` 再保存覆盖同一路径（或另存 `shot_{i}_capped` 后以它为成品路径——两者择一，测试以 `shots[i]["image"]` 为准）；
     - `verdict = critic.evaluate(ctx, path, brief, reviewer=self.reviewer)`；
     - 追加一行：`{"attempt": i, "shot": i, "title": shot.get("title") or "", "image": str(path), "passed": bool(verdict.passed), "score": verdict.score, "hard_fails": list(verdict.hard_fails), "method": verdict.method}`；单张出异常则追加 `{"attempt": i, "shot": i, "title": ..., "image": "", "passed": False, "error": str(exc)}` 继续下一张；
  4. 收尾：`images = [r["image"] for r in rows if r.get("image")]`；`images` 为空 → `StepResult(ok=False, note="组图一张都没出成：" + 第一张的错误, data={"attempts": rows, "shots": rows})`；否则 `StepResult(ok=True, note=f"组图 {len(images)}/{len(shots)} 张完成", data={"images": images, "shots": rows, "attempts": rows, "image": images[0], "verdict": {...聚合...}})`。聚合 verdict：`{"passed": all(r.get("passed") for r in rows if r.get("image")), "score": 有分数的行取平均或 None, "hard_fails": 去重合并, "reasons": [], "suggestions": [], "details": {}, "method": "series"}`。
     - 注意 `summary()` 里的 `attempts` / `verdict` 直接来自 `artifacts`，这样就能自动带上（见下）。
- `agent/runtime.py::_handle_deliver`：支持整组（104 号的 mock → `outputs/_mock/` 规则不变）：
  - `images = [p for p in (artifacts.get("images") or []) if p and Path(str(p)).is_file()]`；
  - 有 `images`：逐个存 `target_dir / f"agent_{ctx.run_id}_{safe_style}_{idx:02d}.jpg"`（idx 从 1 起两位补零），`finals = [str(p) ...]`；`compare` 仍只对第 1 张做（有 `brief.inputs[0]` 才做，失败不阻断）；返回 `data={"final": finals[0], "finals": finals, "compare": compare, "image": str(images[0])}`，note 写 `f"已保存 {len(finals)} 张：{finals[0].split('/')[-1]} 等"`（用 Path.name，别真用 split('/')）；
  - 没有 `images`：走原来的单张分支，输出里加 `"finals": [str(final)]` 也可以（幂等）。
- `agent/runtime.py::summary()`：加 `"finals": [str(p) for p in (artifacts.get("finals") or ([artifacts["final"]] if artifacts.get("final") else []))]`、`"shots": list(artifacts.get("shots") or [])`（不改已有字段）。
- `agent/runtime.py::plan_card()`：加 `"shots": [{"title": s.get("title",""), "caption": s.get("caption","")} for s in (self.brief.shots or [])]`。
- `agent/ui.py::format_summary`：`status == "done"` 且 `len(summary.get("finals") or []) > 1` 时，把「成品：xxx.jpg」换成「成品：N 张（xxx.jpg 等）」；其它不变。`gallery_paths` 不用改（attempts 行里带 image）。

## 4. 验收

1. 新增 `tests/test_series.py`：
   - `validate_brief`：3 张合法 shots 通过；第 2 张缺 `visual` 抛 `BriefError` 且消息含「第 2 张」；5 张抛「2–4 张」；3 张但 `max_images=2` 抛「超过本次张数上限」；
   - `plan`：`Brief(scenario="style", style="水彩", inputs=[图], shots=[3 张], max_images=3)` → `[s.kind for s in steps] == ["series.render", "deliver"]`，`step.params["shots"]` 长度 3，`estimate(...)` 为 `{"images": 3, "cost_cny": 0.36, ...}`；`scenario="color"` + shots → `PlannerError`；没有 shots 时旧行为完全不变（老测试仍绿）；
   - runtime mock：style 3 张 shots（第 2 张带 `caption="第二张字幕"`）→ `status == "done"`；`len(summary["finals"]) == 3` 且 3 个文件都在 `outputs`（mock 下在 `outputs/_mock/`）；文件名含 `run_id` 与 `_01/_02/_03`；`summary["shots"]` 3 行、第 2 行 `caption` 生效（打开第 2 张底部有黑条，第 1 张没有）；`images_used == 3`；`steps` 两步全 done；
   - create 场景组图（0 输入、2 张 shots）mock 跑通；meme 场景组图（0 输入、2 张）mock 跑通；
   - 单张失败不中断：`unittest.mock.patch("agent.runtime.gateway.generate")` 让第 2 次调用抛 `RuntimeError("boom")`（第 1、3 次正常返回 768×768 的 PIL 图）→ `status == "done"`，`len(finals) == 2`，`shots[1]["image"] == ""`；
   - 全部失败：patch `gateway.generate` 总抛错 → `status == "failed"`，`finals == []`；
   - `format_summary` 对 3 张 finals 的 summary 文案含「3 张」。
2. 全量单测全绿（除 `test_style_lab_mock`）；`trae_result.md` 写改动点、测试数；`e2e_smoke` 不必跑（没动 UI 行为，只动了 `format_summary` 一个分支）。
3. 不真调 API；不 commit / 不 push。

## 5. 不要做的事

- 不做「谁写 shots」（套图导演、梗研究）——109+；
- 不改 `_handle_style/_handle_compose/_handle_element/_handle_meme/_handle_color` 的单张逻辑（`_handle_style` 只保留 105 的 `size` 传递）；
- 不动 `outputs/` 里现有 36 个文件；不 commit / 不 push。