# 115 — 自动创作 CLI（agent.auto）支持组图：分镜 + 梗卡 + 字幕 + 画幅

> 对话里的创作 Agent 已经会 组图 / 梗卡 / 字幕 / 画幅，`agent/auto.py` 还停在「一条选题 → 1 张风格化」。
> 本任务让 `python -m agent.auto --topic "帮我做一组3张16:9的凡人修仙传边界大战宣传图，韩立名震天南，银月可爱一点"` 能像对话里一样出 **3 张成套组图**（`create` 场景 / 分镜 / 梗卡 / 每张字幕 / 画幅），manifest 和终端清单都说得清楚。
> 全部 mock / 离线单测，**不真调 API**；不改对话层 / runtime / planner / promptsmith / critic / series_director / researcher；不 commit / 不 push。依赖 105~114 已验收（1022 tests）。

---

## 0. 事实锚点

- `agent/auto.py` 顶部：`from agent import hotspot, ideator, policy, scout`；`from agent.brief import Brief, BriefError, detect_aspect, normalize_aspect`。→ **加** `researcher, series_director`（都是纯函数/可注入，无循环依赖）。
- `agent/auto.py::build_brief(topic, *, image=None, style="", index=0, aspect="") -> Brief`（约 167 行起）：现在无条件挑样例底图 → `scenario="style"`、`inputs=[str(img)]`、`max_images=1`、`hard_requirements=["no_face_change"] if "portrait" in img.name else []`、`budget_cny=0.5`、`max_seconds=180`、`extra={"raw","extra_text","compose_prompt"}`、`aspect=normalize_aspect(aspect) or detect_aspect(goal)`。
- `agent/auto.py::run_batch(count, *, topics, direction, style, input_path, mock, max_cost, outputs_dir, runs_root, loader, exclude_ids, plan_only, use_history, aspect)`（约 240 行起）：`pick_topics` → `for index, topic in enumerate(picked):` item 字典（字段 `index/status/topic/.../style/concept/route/image/final/...`）→ **先**预算闸门 `if estimated + unit > float(max_cost) + 1e-9: skipped` → `build_brief(...)` → 真实模式 concept 闸门（`if not mock and not plan_only:`，内部用 `brief.inputs` / `ideator.make_concept`…）→ `item["style"] / item["image"] = Path(brief.inputs[0]).name` → `estimated += unit` → `if plan_only: planned` → `runtime = AgentRuntime(...); runtime.prepare(brief); summary = runtime.run()` → `final = summary["final"]; ok = status=="done" and Path(final).is_file()` → `item.update({status, run_id, final, attempts, images_used, cost_cny, seconds, error})`。
- `summary`（runtime.summary）：`status / final / finals(list) / shots(list[dict]) / attempt`… 组图成功时 `final = finals[0]`，`finals` 是 outputs 里 N 张成品路径，`shots` 每行含 `shot,title,caption,image,passed,score`。
- `series_director.detect_shots(text) -> int`（「一组/3张/组图」→ 张数，没有 → 0）；`series_director.make_shots(goal, *, count=3, concept=None, lore=None, mock=False, chat_fn=None) -> list[dict]`（每项 `title/visual/caption`；mock=True 规则版不出网）。
- `researcher.research(text, *, mock=False, chat_fn=None) -> dict`（命中 `data/meme_lore/lore.json` 返卡 `id/title/gist/points/must_include/captions`；mock=True 不出网；没命中返 {}）。
- `agent/brief.py` 校验：`1 <= max_images <= 4`、`0.01 <= budget_cny <= 2.0`、`30 <= max_seconds <= 600`；`len(shots) >= 2` 时要求 `count <= max_images`。
- 对话侧 `ui._brief_from_intent` 组图写法（110/111）：`shots = series_director.make_shots(goal, count=count, concept=concept, lore=lore, mock=mock)`；`max_images = max(base, count)`；`extra["lore"] = lore`。
- 既有 `tests/test_agent_auto.py` 必须全绿（单张旧行为不能被破坏）。

---

## 1. `agent/auto.py::build_brief`：加 `shots=0, mock=True`，`count >= 2` 走「组图自由创作」

### 1.1 签名 + 张数判定

```python
def build_brief(topic: dict, *, image=None, style="", index=0, aspect="", shots=0, mock=True) -> Brief:
```

模块里加个小函数：

```python
def _shot_count(goal: str, shots) -> int:
    """组图张数：显式 2~4 优先（>4 收到 4，1 = 强制单张）；0/空 = 从文字里认「一组/3 张/组图」。"""
    try:
        want = int(shots or 0)
    except (TypeError, ValueError):
        want = 0
    if want == 1:
        return 0
    if want >= 2:
        return min(4, want)
    detected = series_director.detect_shots(goal)
    return detected if detected >= 2 else 0
```

`goal` 先算出来（现有那行 `goal = str(data.get("goal") or "").strip()[:500] or "…"`），然后：

```python
    count = _shot_count(goal, shots)
    aspect_value = normalize_aspect(aspect) or detect_aspect(goal)
    if count >= 2:
        ...（见 1.2）...
        return Brief(...)
    ...（现有单张逻辑原样：挑样例底图 / scenario="style" / hards / budget 0.5 / aspect 用 aspect_value）...
```

（单张逻辑里 `aspect=` 也换成刚落好的 `aspect_value`，行为等价。）

### 1.2 组图分支（不挑样例底图，走 `create` 自由创作）

```python
    if count >= 2:
        lore = researcher.research(goal, mock=bool(mock))
        storyboard = series_director.make_shots(
            goal, count=count, concept={}, lore=lore, mock=bool(mock)
        )
        explicit = str(style or "").strip()
        names = _style_names()
        picked = explicit if (explicit and explicit != "rotate" and (not names or explicit in names)) else ""
        # 组图是自由创作：不套「水彩/古典油画/赛博朋克」轮换，风格只认显式指定（听需求/梗卡）
        extra = {"raw": goal, "extra_text": goal, "compose_prompt": goal}
        if lore:
            extra["lore"] = lore
        return Brief(
            goal=goal,
            scenario="create",
            style=picked,
            style_hint=picked,
            mode="标准",
            hard_requirements=[],
            inputs=[],
            max_images=count,
            max_seconds=300,
            budget_cny=min(2.0, round(0.2 * count, 2)),
            hotspot=dict(data.get("hotspot") or {}),
            extra=extra,
            output_size="2K",
            aspect=aspect_value,
            shots=storyboard,
        )
```

要点：`image` 参数在组图分支**不用**（用户没指定就不强行塞样例底图）；`count >= 2` 时 `len(storyboard)` 就是 `count`（规则版/LLM 版都按 count 返回）；`lore` 进 `extra["lore"]` → 后续 `promptsmith`/`critic` 的梗要素卡逻辑自动生效（111/112 号）。

## 2. `agent/auto.py::run_batch`：串组图 + 预算按张数算 + manifest 记整组

### 2.1 签名
`run_batch(count=DEFAULT_COUNT, *, topics=None, direction="rotate", style="rotate", input_path=None, mock=True, max_cost=1.0, outputs_dir=None, runs_root=None, loader=None, exclude_ids=(), plan_only=False, use_history=False, aspect="", shots=0)`

### 2.2 item 字段（在现有字典里追加，全部有默认值）
```python
            "shot_count": 0,      # 1 = 单张；>=2 = 组图张数
            "finals": [],         # 成品列表（单张也就长 1；原来 "final" 保留）
            "storyboard": [],     # 计划分镜：[{"index":1,"title":"封面","caption":"…"}, …]（单张为 []）
```
（"shots" 这个名字留给运行后 summary 的行，别拿来当计划分镜。）

### 2.3 循环顺序：先 build_brief → 再按张数过预算闸门

把现在「先闸门再 build_brief」改成：

```python
        if estimated + unit > float(max_cost) + 1e-9:  # ← 这 4 行删掉挪到下面
            ...
        try:
            style_arg = "" if str(style) == "rotate" else str(style)
            brief = build_brief(
                topic, image=input_path, style=style_arg, index=index,
                aspect=aspect, shots=shots, mock=bool(mock),
            )
            storyboard = [dict(s) for s in (brief.shots or []) if isinstance(s, dict)]
            group = len(storyboard) >= 2
            est = unit * (len(storyboard) if group else 1)
            if estimated + est > float(max_cost) + 1e-9:
                item.update({"status": "skipped", "reason": "预算不足"})
                items.append(item)
                continue
            item["shot_count"] = len(storyboard) if group else 1
            if group:
                item["storyboard"] = [
                    {"index": i, "title": str(s.get("title") or ""), "caption": str(s.get("caption") or "")}
                    for i, s in enumerate(storyboard, start=1)
                ]
            # 真实模式 concept 闸门：组图不跑（分镜本身就是创意）
            if not mock and not plan_only and not group:
                ...（现有 concept 代码原样）...
            item["style"] = brief.style
            item["image"] = Path(brief.inputs[0]).name if brief.inputs else ""
            estimated += est
            if plan_only:
                item.update({"status": "planned", "estimate_cny": round(est, 2)})
                items.append(item)
                continue
            runtime = AgentRuntime(runs_root=runs_root, outputs_dir=outputs_dir, mock=bool(mock))
            runtime.prepare(brief)
            summary = runtime.run()
            final = str(summary.get("final") or "")
            finals = [str(p) for p in (summary.get("finals") or []) if str(p)]
            if not finals and final:
                finals = [final]
            ok = summary.get("status") == "done" and bool(finals) and all(Path(p).is_file() for p in finals)
            item.update({
                "status": "done" if ok else "failed",
                "run_id": summary.get("run_id", ""),
                "final": final,
                "finals": finals,
                "attempts": len(summary.get("attempts") or []),
                "images_used": summary.get("images_used", 0),
                "cost_cny": summary.get("cost_used_cny", 0.0),
                "seconds": summary.get("seconds", 0.0),
                "error": summary.get("error", ""),
            })
            if group:
                item["shots"] = [
                    {k: row.get(k) for k in ("shot", "title", "caption", "passed", "score")}
                    for row in (summary.get("shots") or []) if isinstance(row, dict)
                ]
        except Exception as exc:
            item.update({"status": "failed", "error": str(exc)})
        items.append(item)
```

（注意：被 `continue` 跳过的 skipped 项要 `items.append(item)`——现有代码就是这么写的，保持。）

## 3. 终端清单（`format_plan` / `format_manifest`）

- `format_plan`：某条 `shot_count >= 2` 时，在 `风格：…` 后插入 `f"分镜：{n} 张"`；组图 `底图：—` 正常显示（`item.get("image") or '—'` 已能处理空串）。
- `format_manifest`：
  - 同样在 parts 里插 `f"分镜：{n} 张"`；
  - 该条下面追加一行分镜明细（仅 `len(storyboard) >= 2`）：
    `    f"分镜：{' '.join(f'{s['index']}.{s['title']}《{s['caption']}》' if s['caption'] else f'{s['index']}.{s['title']}' for s in storyboard)}"`（注意 py3.13 嵌套引号没问题，写清楚点也可用拼接）
  - 末尾「成品（已进作品库 outputs/）：」的列表：不再只取 `item["final"]`，改成把每条 `item.get("finals") or ([item["final"]] if item.get("final") else [])` 全铺开（单张结果不变；组图列出 N 条）。

## 4. CLI `main()`

- 新增参数：`parser.add_argument("--shots", type=int, default=0, help="组图张数 2~4（0=从选题文字里自动认「一组/3张/组图」；1=强制单张）")`
- `run_batch(..., shots=args.shots)`。

## 5. 验收：新建 `tests/test_agent_auto_series.py`（≥ 10 条，全离线、tmp 目录）

1. `build_brief({"goal": "帮我做一组3张16:9的凡人修仙传边界大战宣传图，韩立名震天南，银月可爱一点"}, mock=True)` → `scenario == "create"`、`len(shots) == 3`、`inputs == []`、`max_images == 3`、`aspect == "16:9"`、`extra["lore"]["id"] == "fanren_bianjie"`、每张 `title/visual/caption` 非空；
2. 少描述例：「灭霸和小浣熊以及扎啤梗挺火的，做一组梗图」→ `lore.id == "meme_mieba_zhapi"`、3 张分镜、字幕非空；
3. 「做一个诸葛青的竖图梗图…」+ `shots=2` → 组图 2 张、`aspect == "3:4"`、`lore.id == "yiren_zhugeqing"`；
4. 同一句组图文字 + `shots=1` → **旧单张路径**：`scenario == "style"`、`inputs` 非空、`shots == []`；`shots=5` → 收到 4 张；
5. 非组图文字（圆猫/风景之类）默认 `shots=0` → 旧行为完全不变（`scenario == "style"`、有样例底图、`style` 是轮换值）；
6. `mock` 透传：patch `agent.auto.researcher.research` 与 `agent.auto.series_director.make_shots` 为假函数，`build_brief(..., shots=2, mock=False)` → 两个都被以 `mock=False` 调过；
7. `run_batch(1, topics=[组图文字], mock=True, outputs_dir=tmp/out, runs_root=tmp/runs)` → `items[0]["status"] == "done"`、`shot_count == 3`、`len(finals) == 3` 且三个文件都存在、`len(storyboard) == 3`、`len(item["shots"]) == 3`、`totals["images"] >= 3`、`manifest_path` 文件存在且 JSON 内容一致；
8. 预算闸门按张数：`max_cost=0.2` + 组图文字 → `status == "skipped"`、`reason == "预算不足"`；同参数 + 单张文字 → `status == "done"`；
9. `format_manifest(manifest)` 含「分镜：3 张」「封面」「成品（已进作品库 outputs/）」，且 3 个 finals 文件名都在输出里；`format_plan(plan_only manifest)` 含「分镜：3 张」与 `预估 ¥0.36`（3×0.12）；
10. CLI：`auto.main(["--topic", "帮我做一组3张16:9的凡人修仙传边界大战宣传图，韩立名震天南，银月可爱一点", "--out-dir", str(tmp_out), "--runs-dir", str(tmp_runs)]) == 0`，`capsys`/重定向的 stdout 含「分镜：3 张」与「成品」；单张 `--topic "秋日湖边的风景照"` 的 stdout 不含「分镜：」；
11. 全量单测全绿（除已知 `test_style_lab_mock`），`outputs` 顶层 36 个文件不变；`trae_result.md` 写改动点 + 测试数。

## 6. 不要做的事

- 不改 `agent/ui.py`、`agent/runtime.py`、`agent/planner.py`、`agent/promptsmith.py`、`agent/critic.py`、`agent/series_director.py`、`agent/researcher.py`、`agent/brief.py`、`agent/director.py`、`app.py`；
- 组图分支不挑样例底图、不套 `DEFAULT_STYLE_ROTATION`、不跑 concept 闸门；
- 单张旧路径（`count < 2`）的所有字段/行为保持不变；
- 不真调 API / 不出网；不 commit / 不 push。