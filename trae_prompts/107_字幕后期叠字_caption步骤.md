# 107 — 字幕后期叠字：成品支持 `caption` / `caption_style`（出图之后再叠，不交给生图模型）

> 用户原话：「整体可以微仰拍…再用网络热梗牢大的脸部图替换到诸葛青的脸部，然后**配上相关字幕**，形成反差感」
> 现在的 planner 里**没有加字步骤**（`caption.draw` 能力在 `policy.CAPABILITIES` 里登记了 `ready`，但从没被任何 step 用过）；把中文文字交给生图模型容易乱码。
> 本任务：`Brief` 带 `caption` 时，在「出图」与「评审」之间插一步本地 `caption.draw`（`modules/caption.py::draw_caption`，零网络、零成本），成品就是叠好字的图。全部 mock / 单测，不真调 API。

---

## 0. 事实锚点

- `agent/contracts.py::Brief`：已有 `wants_text: bool = False`（没被 planner 用过）。
- `modules/caption.py::draw_caption(img, text, style="subtitle", font_path=None)`：`style ∈ subtitle / bar / bubble / free`（bar 同 subtitle）；返回新 PIL.Image，不修改原图；没字体时原样返回 copy。**不要改 caption.py 的绘制逻辑**。
- `agent/planner.py::plan` 返回 `Plan(steps=[image_step, _critic_step(brief), _deliver_step()])`；`_critic_step` / `_deliver_step` 现成；`estimate()` 只统计 `IMAGE_KINDS` 与 `color.adjust`（`caption.draw` 会被跳过，正好 0 元）。
- `agent/runtime.py`：handlers 字典（110–118 行）；各图片 handler 都把成品路径塞进 `artifacts["image"]`，`_handle_critic` 读 `artifacts["verdict"]`，`_handle_deliver` 读 `artifacts["image"]`（并把 `image` 存成成品）。执行器每步 `self._state["artifacts"].update(step.output)`（executor.py 251 行）——所以 caption 步只要返回 `{"image": 新路径}`，后面的评审和交付自动用叠字后的图。
- `agent/critic.py::build_review_messages`（265 行起）拼 VLM 评审的 user prompt；`RUBRIC_LINES` 里 `clean` 维度写的是「5=无文字…」（第 46 行）。
- `agent/brief.py::brief_summary`。
- `agent/ui.py::format_plan` 逐条列 `card["steps"]`，不用改。

---

## 1. 契约 + 校验

- `agent/contracts.py::Brief` 加两个字段（放 `wants_text` 旁边）：
  ```python
  caption: str = ""            # 成品字幕（后期本地叠加；空 = 不加字）
  caption_style: str = "subtitle"  # subtitle / bar / bubble / free
  ```
- `agent/brief.py`：
  - 常量 `CAPTION_STYLES = ("subtitle", "bar", "bubble", "free")`；
  - `validate_brief`：`brief.caption = str(brief.caption or "").strip()[:120]`；`caption_style` 不在 `CAPTION_STYLES` 就回 `"subtitle"`；若 `"no_text" in brief.hard_requirements` → `brief.caption = ""`（硬要求不加字优先，静默清空）；
  - `brief_summary`：**有 caption 才**在末尾追加 `f"｜字幕：{brief.caption[:12]}"`（空 caption 时输出保持原样）。

## 2. 计划器：插入 caption 步骤

- `agent/planner.py::plan`：造好 `image_step` 之后：
  ```python
  steps = [image_step]
  if brief.caption and "no_text" not in brief.hard_requirements and function_id != "color.adjust":
      steps.append(Step(
          id="caption", kind="caption.draw",
          title="叠加字幕",
          detail=f"「{_clip(brief.caption, 16)}」·{brief.caption_style}",
          params={"text": brief.caption, "style": brief.caption_style},
      ))
  steps.append(_critic_step(brief))
  steps.append(_deliver_step())
  return Plan(steps=steps)
  ```
  caption 为空时仍是原来的 3 步（老测试不受影响）。
- `estimate()`：不用改（`caption.draw` 不是 IMAGE_KINDS 也不是 color.adjust，天然 0 张 0 元）。

## 3. 运行时：`_handle_caption`

- `agent/runtime.py`：handlers 加 `"caption.draw": self._handle_caption`；实现：
  ```python
  def _handle_caption(self, ctx, step, artifacts) -> StepResult:
      params = step.params or {}
      image_path = artifacts.get("image")
      text = str(params.get("text") or "").strip()
      style = str(params.get("style") or "subtitle").strip() or "subtitle"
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
  ```
  （注意 `self.store` 可能在 handler 里为 None 的旧保护照抄其它 handler 的写法。）
- `agent/runtime.py::plan_card()`：加 `"caption": self.brief.caption`（不改已有字段）。
- `agent/critic.py::build_review_messages`：如果 `getattr(brief, "caption", "")` 非空，在 `lines` 里补一句：
  `后期字幕：成品上的字幕「{brief.caption}」是后期叠加的，属于预期内容——不要把它当画面文字瑕疵，`clean` 维度不要因此扣分；重点看字幕和画面是否互补。`

## 4. 验收

1. 新增 `tests/test_caption_step.py`：
   - `plan(Brief(goal="…", scenario="style", style="水彩", inputs=[图], caption="平A先手，你怕不怕"))` → `[s.kind for s in steps] == ["style.transfer", "caption.draw", "critic", "deliver"]`；`estimate(...)["images"] == 1`、`cost_cny == 0.12`；
   - 没有 caption → 仍 3 步；`caption` 但 `hard_requirements=["no_text"]` → 仍 3 步（且 `validate_brief` 把 caption 清空）；
   - `validate_brief`：`caption="  "` → `""`；`caption_style="xxx"` → `"subtitle"`；`caption` 超 120 字截断；
   - `brief_summary` 有 caption 时含「字幕：」、没有时不出现「字幕：」；
   - runtime mock（style 场景，输入一张 256×256 噪声图，`caption="测试字幕ABC"`）：`status == "done"`，4 个 step 全 done，`final` 是叠字后的图；打开成品断言底部中间像素接近黑条（例：`sum(img.getpixel((w//2, h-3))) < 120`——mock 原图底部是亮渐变，叠 bar 后是半透明黑底）；
   - 用 `reviewer` 注入（照 `tests/test_runtime.py` 的用法）断言 **critic 拿到的是叠字后的图**（reviewer 收到的 `image_path` 等于 `artifacts["image"]`、文件名含 `captioned`）；
   - `critic.build_review_messages(Brief(..., caption="平A先手"), 某图)` 的 user_prompt 含「后期字幕」和那句话。
2. 全量单测全绿（除 `test_style_lab_mock`），报告总数与新增条数；`trae_result.md` 写改动点。
3. 不真调 API；不 commit / 不 push。

## 5. 不要做的事

- 不改 `modules/caption.py` 的绘制/字体逻辑；
- 不改概念/路线闸门与 99 号渲染模板；
- 不把 caption 文字塞进生图 prompt（文字只走后期叠加）。