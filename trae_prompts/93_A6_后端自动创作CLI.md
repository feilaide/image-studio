# 93 — A6 后端自动创作：选题 → 批量出图 → 入作品库（开发者自用 CLI）

> v2 阶段表最后一项 **A6**：`选题 → 批量出图 → 入作品库（开发者自用）`。
> A5-1（91 号）/ A5-2（92 号）均已验收通过（802 tests）。
> 这一轮纯后端 + CLI：**不改任何 UI（`app.py` / `agent/ui.py` 零改动）**，默认演练模式（不花钱、不出网），`--real` 才真调 Seedream。

---

## 0. 目标（用户视角的一句话）

开发者（项目机主）在 `D:\项目\image-studio` 双击 `自动创作.bat` 或敲 `py -m agent.auto --count 3`：
**自动从本地热点库选题 → 给每条选题定方向/风格/底图 → 走现有 AgentRuntime 闭环出图 → 成品落到 `outputs/`（就是「作品库」扫的目录）→ 终端打印一张清单 + 写一份 manifest**。

复用（不许重写）：`hotspot.load_candidates / suggest_directions`、`brief.validate_brief`、`AgentRuntime(runs_root=, outputs_dir=, mock=)`（`prepare(brief)` → `run()` → summary 的 `final / status / cost_used_cny / images_used / error`）、`gateway.Budget` 内建预算、`policy.MODELS["seedream-4.0"].unit_cost_cny`。

---

## 1. 新建 `agent/auto.py`（唯一新模块，纯本地、可注入、可离线测）

模块边界：不 import `agent.ui` / `app`；只 import `agent.hotspot`、`agent.brief`（`Brief / validate_brief`）、`agent.runtime.AgentRuntime`、`agent.policy`、`modules.style_lab`；CLI 入口 `main(argv=None) -> int` + `if __name__ == "__main__": raise SystemExit(main())`。

### 1.1 常量

```python
DEFAULT_COUNT = 3
DEFAULT_STYLE_ROTATION = ("水彩", "古典油画", "赛博朋克")   # 三个 reliability=ok 的稳妥风格
DIRECTION_IDS = ("faithful", "contrast", "poster")
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = PROJECT_ROOT / "assets" / "samples"
```

### 1.2 `_sample_for(text: str) -> str`（按关键词挑内置底图，返回文件名字符串）

| text 含 | 返回 |
|---|---|
| `柯基` / `狗` / `猫` / `宠物` | `style_sample_corgi.jpg` |
| `湖` / `山` / `风景` / `景` / `天空` / `城市`（不含前面命中） | `style_sample_lake.jpg` |
| 其它（默认） | `style_sample_portrait.jpg` |

只返回文件名（拼路径交给 `build_brief`：`SAMPLES_DIR / name`）。

### 1.3 `pick_topics(count=DEFAULT_COUNT, *, topics=None, direction="rotate", loader=None, exclude_ids=()) -> list[dict]`

**A. `topics` 给了**（`list[str]` 或逗号/分号/换行分隔的 `str`）：按顺序清洗出非空字符串（`strip`、去重、`[:500]`），返回：
```python
{"kind": "topic", "id": "", "event": text[:60], "source": "",
 "direction_id": "free", "direction_label": "自由命题",
 "goal": text, "extra": "", "style": "", "hotspot": {}}
```

**B. `topics` 为空（热点选题）**：
- `cands = hotspot.load_candidates(hotspot.MAX_LIMIT, loader=loader)`（已按 hot_value 排好、已过敏感词）；
- 跳过 `id in exclude_ids` 的；`dirs = hotspot.suggest_directions(c, limit=3)` 为空也跳过；
- 方向选择：`direction == "rotate"` → 按**入选序号** i 取 `dirs[i % len(dirs)]`（第 1 条 faithful、第 2 条 contrast、第 3 条 poster…）；否则取 `id == direction` 的那条，找不到退回 `dirs[0]`；
- 每条产出：
```python
{"kind": "hotspot", "id": c["id"], "event": c["event"], "source": c["source"],
 "direction_id": d["id"], "direction_label": d["label"],
 "goal": d["goal"], "extra": d["extra"], "style": c["style"],
 "hotspot": {"event": c["event"], "source": c["source"], "meme_point": c["meme_point"],
             "role": c["role"], "scene": c["scene"], "elements": list(c["elements"])}}
```
- 取满 `count` 条就停；候选不够就返回几条算几条（不报错）；`count<=0` → `[]`。

### 1.4 `_is_unreliable(style: str) -> bool`

扫 `policy.MODELS[*].reliability.get(style, "") == "unreliable"`（即 `国风工笔` 返回 True；其它 False）。

### 1.5 `build_brief(topic: dict, *, image=None, style="", index=0) -> Brief`

- **风格**（优先序）：① 显式 `style` 参数且是风格库里的名字 → 用它；② `topic["style"]` 合法且**不是 unreliable** → 用它；③ 否则 `DEFAULT_STYLE_ROTATION[index % 3]`（候选风格是 `国风工笔` 时被 ③ 换掉）。风格名合法性用 `modules.style_lab.list_styles()` 的 name 集合判断（列表读不到就退回 ①/③）。
- **底图**：`image` 参数（相对路径按 `PROJECT_ROOT` 解析）→ 否则 `SAMPLES_DIR / _sample_for(topic["goal"] + " " + topic["event"])`；`Path.is_file()` 为假时退回 `style_sample_portrait.jpg`；两者都不在 → `BriefError("找不到底图：…")`。
- **硬要求**：底图文件名含 `portrait` → `["no_face_change"]`；否则 `[]`。
- 返回：
```python
Brief(goal=topic["goal"][:500], scenario="style", style=style, style_hint=style, mode="轻量",
      hard_requirements=hards, inputs=[str(img)], max_images=1, max_seconds=180, budget_cny=0.5,
      hotspot=dict(topic.get("hotspot") or {}),
      extra={"raw": topic["goal"], "extra_text": topic.get("extra") or "",
             "compose_prompt": topic.get("extra") or ""},
      output_size="2K", source_image=str(img))
```

### 1.6 `run_batch(...) -> dict`

```python
def run_batch(
    count=DEFAULT_COUNT, *, topics=None, direction="rotate", style="rotate", input_path=None,
    mock=True, max_cost=1.0, outputs_dir=None, runs_root=None, loader=None,
    exclude_ids=(), plan_only=False, use_history=False,
) -> dict:
```

1. **历史去重**（仅 `use_history=True`）：`base = Path(runs_root) if runs_root else PROJECT_ROOT / "runs"`；读 `base / "auto" / "used.json"`（`{"ids": [...]}`，读不到当空）；把里面的 ids 并进 `exclude_ids`。
2. `topics_picked = pick_topics(count, topics=topics, direction=direction, loader=loader, exclude_ids=exclude_ids)`；为空 → 返回 manifest（items=[]，`note="没有可用选题"`）。
3. 风格参数：`style == "rotate"` → `build_brief` 用轮换（按 index）；否则把该字符串作为显式 style 传给每条。
4. 逐条处理（**单条失败不中断整批**，异常一律 catch 成 `status="failed"` + `error`）：
   - 预算闸门（预估）：`unit = policy.MODELS["seedream-4.0"].unit_cost_cny`；每条预估 `unit * 1`；累计预估 + 本条预估 > `max_cost + 1e-9` → 本条 `status="skipped", reason="预算不足"`，后面全部 skipped；
   - `plan_only` → 不建 runtime、不出图，item `status="planned"`，含 `estimate_cny=round(unit,2)`；
   - 否则：`brief = build_brief(topic, image=input_path, style=…, index=i)`；
     `rt = AgentRuntime(runs_root=runs_root, outputs_dir=outputs_dir, mock=bool(mock))`；
     `rt.prepare(brief)` → `summary = rt.run()`；
     `ok = summary.get("status") == "done" and Path(summary.get("final") or "").is_file()`；
     item = `{"index": i+1, "status": "done" if ok else "failed", "topic": topic["event"], "topic_id": topic["id"], "direction": topic["direction_id"], "direction_label": topic["direction_label"], "goal": topic["goal"], "style": brief.style, "image": topic 底图名, "run_id": summary.get("run_id",""), "final": summary.get("final",""), "attempts": len(summary.get("attempts") or []), "images_used": summary.get("images_used",0), "cost_cny": summary.get("cost_used_cny",0.0), "seconds": summary.get("seconds",0.0), "error": summary.get("error","")}`；
   - `inputs` / `outputs_dir`：`outputs_dir` 传 None 时由 AgentRuntime 用项目 `outputs/`（默认行为，正合「入作品库」）。
5. **批次号**：`auto_YYYYMMDD_HHMMSS_<4位hex>`。
6. **manifest**：
```python
{"batch_id": batch_id, "created_at": iso, "mock": bool(mock), "count": len(items),
 "max_cost": float(max_cost), "plan_only": bool(plan_only),
 "items": items,
 "totals": {"done": n_done, "failed": n_failed, "skipped": n_skipped,
            "planned": n_planned, "cost_cny": round(sum, 4), "images": sum},
 "note": note}
```
   - `plan_only` → **不写任何文件**（不建 runs/auto 目录、不写 manifest、不动 used.json）；
   - 非 plan_only → 写 `base / "auto" / batch_id / "manifest.json"`（`ensure_ascii=False, indent=2`）；`use_history` 且非 plan_only → 把本批 `status=="done"` 且 `topic_id` 非空的 id 追加进 `used.json`（去重、保留最近 200 个）；manifest 里加 `"manifest_path"` 与（如启用）`"used_file"`。
7. 返回 manifest dict。

### 1.7 `format_plan(manifest) -> str` / `format_manifest(manifest) -> str`

纯文本中文清单（无 JSON、无英文术语堆砌），给终端打印：

```
自动创作 · 演练模式 · 批次 auto_20261220_153012_ab12（选题 3 条，预算上限 ¥1.00）
1. [热点] 灰太狼&红太狼… ｜ 方向：还原热点 ｜ 风格：3D皮克斯 ｜ 底图：style_sample_portrait.jpg ｜ 预估 ¥0.12
...
（plan_only 末尾追加一行：只看了选题，没有出图；去掉 --plan-only 就会按这个清单开始创作。）
```

`format_manifest`：上面每项后加状态（成功/失败/跳过/仅计划）+ 成品路径（`final` 相对 `PROJECT_ROOT` 的路径）+ 失败原因；末尾汇总：
```
完成：成功 3 · 失败 0 · 跳过 0 ｜ 实际花费 ¥0.00（演练）｜ 用时 2.1s
成品（已进作品库 outputs/）：
  - outputs/agent_20261220_153012_ab12_水彩.jpg
批次清单：runs/auto/auto_20261220_153012_ab12/manifest.json
```
（失败 0 / 跳过 0 时省略对应项；无成品时写「本批没有成品」，不报错。）

### 1.8 CLI `main(argv=None) -> int`

`argparse`：
| 参数 | 默认 | 说明 |
|---|---|---|
| `--count N` | 3 | 选题条数（`--topics` 给定时忽略） |
| `--topics "A,B"` | — | 手输选题，逗号/分号/顿号分隔（中英文都行） |
| `--direction` | `rotate` | `rotate / faithful / contrast / poster` |
| `--style` | `rotate` | `rotate` 或某个内置风格名 |
| `--input 路径` | — | 指定底图（默认按选题关键词挑样例） |
| `--real` | 关 | 真出图（不传就是演练：不花钱、不出网、占位图） |
| `--max-cost` | 1.0 | 本批预估花费上限（¥） |
| `--plan-only` | 关 | 只看选题和计划，不出图、不写文件 |
| `--no-dedupe` | 关 | 不用 `used.json` 历史去重 |
| `--out-dir` / `--runs-dir` | 项目默认 | 测试/隔离用，透传 `run_batch` |

流程：解析参数 → `run_batch(..., use_history=not args.no_dedupe, plan_only=args.plan_only, ...)` → `print(format_plan or format_manifest)` → 返回 0；参数/异常（如底图缺失 `BriefError`）→ `print("自动创作失败：…")` 返回 1。
`--topics` 的分隔用 `re.split(r"[,，;；、\n]+", text)`。
**演练模式下不读 `.env`、不发任何网络请求**（`mock=True` 一路到底；不打印/不落盘任何 key）。

### 1.9 根目录 `自动创作.bat`（双击即用）

```bat
@echo off
chcp 65001>nul
cd /d "D:\项目\image-studio"
py -m agent.auto %*
pause
```
（UTF-8 无 BOM 保存。）

---

## 2. 单元测试：新建 `tests/test_agent_auto.py`（≥12 条，全部离线、tmp 目录、fixture loader）

fixture loader（函数返回 raw rows 列表）：3 条安全候选（hot_value 依次 300/200/100，`style` 分别 `日系动漫` / `国风工笔` / `3D皮克斯`，含 event/role/scene/elements/meme_point）+ 1 条含 `赌博` 的不安全候选（应被 `is_safe` 滤掉）。

1. `test_pick_topics_from_candidates`：返回 3 条；event 按 hot 降序；不含赌博那条；每条 `direction_id in DIRECTION_IDS`、`goal/extra` 非空；
2. `test_pick_topics_rotate_directions`：默认 rotate → 第 1/2/3 条方向依次 `faithful / contrast / poster`；
3. `test_pick_topics_fixed_direction`：`direction="poster"` → 全 poster；
4. `test_pick_topics_exclude_and_exhaust`：`exclude_ids=(第一条 id,)` → 第一条换成原第 2 条；`count=10` → 只返回 3 条不报错；`count=0` → `[]`；
5. `test_pick_topics_from_text`：`topics="春樱湖景，赛博雨夜;春樱湖景"` → 2 条（去重）、`kind="topic"`、`direction_id="free"`、`goal` 为原文；
6. `test_sample_for_keywords`：`_sample_for("柯基梗图")→corgi`、`"湖景"→lake`、`"头像"→portrait`、`"随便"→portrait`；
7. `test_build_brief_fields`：候选 topic → `scenario=="style"`、`max_images==1`、`mode=="轻量"`、`inputs[0]` 是样图绝对路径、`hard_requirements==["no_face_change"]`（portrait 底图）、`hotspot["event"]` 带过去、`extra["extra_text"]` 非空；
8. `test_build_brief_style_rules`：候选 style=`国风工笔`（unreliable）→ 被替换成 `水彩`（rotation[0]）；候选 `日系动漫` → 保留；`style="古典油画"` 显式 → 覆盖；`index=1` 且无可用候选风格 → `古典油画`；底图 `style_sample_lake.jpg` 时 `hard_requirements==[]`；
9. `test_run_batch_mock_end_to_end`：`run_batch(count=2, mock=True, outputs_dir=tmp/"out", runs_root=tmp/"runs", loader=fixture)` → `items` 2 条全 `status=="done"`、`final` 文件存在且父目录 == `tmp/out`、文件名以 `agent_` 开头、两个 `run_id` 不同；`totals["done"]==2`；manifest 写在 `tmp/runs/auto/<batch_id>/manifest.json` 且文件内容与返回值一致（batch_id/items 数）；`mock is True`；`totals["cost_cny"]==0`；
10. `test_run_batch_plan_only_no_files`：`plan_only=True` → 每项 `status=="planned"`，`tmp/out` 与 `tmp/runs` 下**没有任何文件**，返回 manifest 无 `manifest_path`；
11. `test_run_batch_budget_skips`：`count=3, max_cost=0.15`（mock）→ 第 1 条 done、后 2 条 `status=="skipped"` 且 `reason` 含「预算」；`totals["skipped"]==2`；out 目录只有 1 张图；
12. `test_run_batch_history_dedupe`：`use_history=True`（fixture 3 条候选）跑第一批 `count=2` → 写 `tmp/runs/auto/used.json` 含 2 个 id；接着再跑 `count=2`（同 runs_root）→ 新批只选剩的那 1 条（不能重复前两条）；
13. `test_format_manifest_text`：`format_manifest(m)` 含 `批次`、`选题` 内容、`成功`、`批次清单`、成品相对路径（`outputs/…` 或传入路径）；`format_plan` 含 `预估` 与「没有出图」提示（plan_only 时）；
14. `test_cli_plan_only`：`main(["--topics", "春樱湖景,雨夜", "--plan-only", "--out-dir", str(tmp), "--runs-dir", str(tmp)])`（用 `contextlib.redirect_stdout` 接输出）→ 返回 0，输出含「春樱湖景」「预估」，tmp 下没有生成任何文件。

（CLI `--topics` 的路径不需要热点库；`--real` 不在单测里跑。）

---

## 3. 命令行实测（必须做，全部用演练模式，不真调 API）

在 `D:\项目\image-studio`，用项目解释器 `C:\Users\86132\AppData\Local\Programs\Python\Python313\python.exe`：

1. **只看计划**：`py -m agent.auto --count 3 --plan-only`
   - 退出码 0；打印 3 条选题（方向/风格/底图/预估 ¥0.12）；`outputs/` 文件数不变；`runs/auto/` 不新增目录；
2. **演练跑一批**：`py -m agent.auto --count 3`
   - 退出码 0；打印 3 条 + 汇总；`outputs/` 新增 3 个 `agent_*.jpg`（文件名与清单一致）；`runs/auto/<batch_id>/manifest.json` 存在；
   - 用一段 Python 验证「入作品库」：`import app; works, total = app._collect_works(OUTPUTS_DIR)` → 新文件在 `[p.name for p in works]` 里；
3. **手输选题 + 固定风格**：`py -m agent.auto --topics "春樱湖景,赛博雨夜" --style 古典油画 --plan-only` → 2 条、方向列显示「自由命题」、风格均为「古典油画」；
4. **预算闸门**：`py -m agent.auto --count 3 --max-cost 0.15` → 成功 1 · 跳过 2；
5. 把 1–5 的真实 stdout 贴进 `trae_result.md`（每段截前 15 行即可），报告 `outputs/` 新增文件名与 manifest 路径。

> 注意：这些实测会在真实 `outputs/` 里多出几张**演练占位图**（`agent_…jpg`），报告里列出文件名即可；
> 若想不污染真实目录，第 2/4 步可加 `--out-dir %TEMP%\a51_out --runs-dir %TEMP%\a51_runs` 并在报告里说明；但**至少要跑一次默认目录**验证「入作品库」成立。

---

## 4. 验证与交付

- `python -m py_compile agent\auto.py`；
- 定向：`python -m unittest tests.test_agent_auto -v`；全量：`python -m unittest discover -s tests -p "test_*.py"`（基线 **802 tests / 1 error** 老 `test_style_lab_mock` 缺 pytest，不能多出任何 fail/error）；
- `trae_result.md`：改动文件清单 + 新增测试名 + 5 步 CLI 输出摘录 + outputs 新增文件名 + manifest 路径。

---

## 5. 不要做的事

- **不改 `app.py` / `agent/ui.py` / `agent/chat.py` / `agent/director.py` / `agent/kb.py`**（UI 与其他模块零改动）；
- 不新增任何 UI 入口、按钮、面板；
- 不联网、不调真实 API（除非调用方显式 `--real`；单测/实测都用演练模式）；
- 不重写 `hotspot / brief / runtime / gateway` 的逻辑，只调用；
- 不做定时调度（cron / 循环守护）——这一轮只做「一次命令 = 一批」；
- 不删除/覆盖 `outputs/` 里已有文件；不把 manifest 写进 `outputs/`（只写 `runs/auto/`）。