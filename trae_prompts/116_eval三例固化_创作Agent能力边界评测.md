# 116 — eval 三例固化：把三条能力边界需求做成可一键回归的评测用例（`eval/agent_cases.json` + `eval/agent_eval.py`）

> 用户给的三条需求（诸葛青竖图梗图 / 凡人边界大战组图 / 灭霸+小浣熊+扎啤少描述组图）到现在只活在对话与临时脚本里——没固化，改动后就不知道「理解→梗卡→分镜→字幕→画幅→出图」这条链有没有退化。
> 本任务：**三例入库 eval**：`eval/agent_cases.json`（3 个 case）+ `eval/agent_eval.py`（跑对话链路：`director.parse_intent` → `ui._brief_from_intent` → `runtime.prepare/run` → 自动核对 → report.json / report.md）+ `tests/test_agent_eval.py`。
> 全部 mock / 离线单测，**不真调 API**、不改 `agent/` 下任何代码；不 commit / 不 push。依赖 105~115 已验收（1036 tests）。

---

## 0. 事实锚点

- `eval/runner.py`（旧 A0-3 12 例）的 CLI 口径：`--mock`（默认）/`--real` + `--allow-real-api`，真实需 `EVAL_ALLOW_REAL=1`；报告写 `eval/report/<run_id>/report.{json,md}`。**不要改它**（新脚本独立）。
- `agent/director.py::parse_intent(text, history=(), *, has_input=False, chat_fn=None, mock=False) -> Intent`；mock=True 走 `intent_from_rules`（规则：scenario/aspect/shots/goal=raw[:120]/hards）。
- `agent/ui.py::_brief_from_intent(intent, image_path, *, mock=False) -> Brief`（1255 行）：`researcher.research(goal, mock=mock)` → `extra["lore"]`；`wants_text` 时 `caption=lore.captions[0][:60]`；`intent.shots>=2` 且 scenario∈(create,meme,style) → `series_director.make_shots(...)` → `brief.shots`。
- `agent/ui.py::format_plan(card)`（604 行）：计划卡 Markdown（含「我理解的梗」梗卡 + 「分镜（N 张）」表 + 步骤）；`runtime.prepare(brief)` 返回 `card`（`runtime.plan_card()`）。
- `agent/runtime.py::AgentRuntime(runs_root=..., outputs_dir=..., mock=True)`：`.prepare(brief)` → `.run()` → `summary`（`status/final/finals/shots/...`）；mock 成品写 `outputs_dir/_mock/`。
- 三例在当前 mock 规则链路上的**基线**（豆包已实测）：
  - 例 1 「异人之下 PC 开服被诸葛青打到神志不清，做一个诸葛青的竖图梗图（3:4），微仰拍帅气 CG 原画，加上火球和风绳的技能图标，配上怨念字幕」→ intent `create/meme/aspect 3:4/shots 0`；brief `meme / aspect 3:4 / 单张 / caption "平A先手，你拿什么跟我打" / wants_text True / style '' / lore yiren_zhugeqing`；`resolved_size` 1728x2304。
  - 例 2 「凡人修仙传边界大战要开始了，做一组3张16:9的宣传图，韩立名震天南（帅、稳），银月可爱俏皮一点，整体有掌控感和大战的震撼感」→ intent `create/create/16:9/shots 3`；brief `create / aspect 16:9 / max_images 3 / shots 3 张（封面"韩立名震天南" / 展开"边界大战，开始了" / 反转"这个二五仔有点可爱"）/ wants_text False（字幕在每张 shot 上）/ lore fanren_bianjie`。
  - 例 3 「灭霸和小浣熊以及扎啤梗挺火的，做一组梗图」→ intent `create/meme/aspect ''/shots 3`；brief `meme / aspect ''（2K 默认）/ shots 3 张（"灭霸的爸爸是灭建国" / "被艾特的都是扎啤" / "我家灭霸不哭"）/ caption "灭霸的爸爸是灭建国" / lore meme_mieba_zhapi`。
- 梗卡字段：`id/title/gist/points/must_include/captions`（`researcher.lore_card`，`must_include` 来自条目 `visual_symbols`）。`lore.json` 三条 id：`yiren_zhugeqing` / `fanren_bianjie` / `meme_mieba_zhapi`。
- `.gitignore` 目前**没有**忽略 `eval/outputs/`、`eval/report/`（旧的 12 例成果已入库）→ 116 新产物目录用 `eval/outputs/agent_*/`、`eval/report/agent_*/`，并加进 `.gitignore`，防止跑一次 eval 就多几十张图进仓库。

---

## 1. 新建 `eval/agent_cases.json`

```json
{
  "schema_version": 1,
  "note": "创作 Agent 能力边界三例（116 号固化）；goal 是喂给对话链路的自然语言需求，其余是核对项。",
  "cases": [
    {
      "id": "zhugeqing_meme",
      "title": "例 1 · 异人之下诸葛青 · 竖图梗图",
      "goal": "异人之下 PC 开服被诸葛青打到神志不清，做一个诸葛青的竖图梗图（3:4），微仰拍帅气 CG 原画，加上火球和风绳的技能图标，配上怨念字幕",
      "raw": "异人之下pc开服，被诸葛青这个角色打到神志不清，于是决定创作相关梗图，以游戏内诸葛青形象为主，做一个竖图（比例自定），尤为特色的就是他超恶心的平a帧数……（完整原话见 docs/创作Agent能力升级_需求确认_20261230.md §1）",
      "shots": 1,
      "aspect": "3:4",
      "lore_id": "yiren_zhugeqing",
      "want_caption": true,
      "plan_terms": ["火球", "风绳"],
      "note": "评论区甩图；牢大脸走用户上传参考图（不自动换真人脸）"
    },
    {
      "id": "fanren_bianjie",
      "title": "例 2 · 凡人边界大战 · 组图宣传图",
      "goal": "凡人修仙传边界大战要开始了，做一组3张16:9的宣传图，韩立名震天南（帅、稳），银月可爱俏皮一点，整体有掌控感和大战的震撼感",
      "raw": "凡人修仙传边界大战要开始了，做一个相关的宣传图……（完整原话见需求确认文档 §1）",
      "shots": 3,
      "aspect": "16:9",
      "lore_id": "fanren_bianjie",
      "want_caption": true,
      "plan_terms": ["韩立", "银月"],
      "note": "某音图文成组；银月 = 别让画面帅得太严肃的可爱调味"
    },
    {
      "id": "mieba_zhapi",
      "title": "例 3 · 灭霸 + 小浣熊 + 扎啤 · 少描述组图",
      "goal": "灭霸和小浣熊以及扎啤梗挺火的，做一组梗图",
      "raw": "灭霸和小浣熊以及扎啤梗挺火的（虽然已经有段时间，但是可以尝试一下相关梗图创作）……（完整原话见需求确认文档 §1）",
      "shots": 3,
      "aspect": "",
      "lore_id": "meme_mieba_zhapi",
      "want_caption": true,
      "plan_terms": ["灭霸", "扎啤"],
      "note": "少描述：agent 自己读梗补全（灭建国 / 扎啤 / 小浣熊）"
    }
  ]
}
```

字段语义：`shots` 期望张数（1 = 单张；2~4 = 组图）；`aspect` 期望画幅，**空串 = 不限定**；`want_caption` = 单张看 `brief.caption` 非空 / 组图看每张 shot 都有 caption；`plan_terms` = 计划卡文本里必须出现的词（验证梗卡/分镜真的进了计划）。

## 2. 新建 `eval/agent_eval.py`

### 2.1 模块骨架

```python
"""116 号：创作 Agent 三例评测固化（eval/agent_cases.json → 对话链路 → 自动核对 → report）。

默认 mock（规则版 intent / 本地梗卡 / 规则版分镜 / 占位图），不出网不花钱；
--real 必须同时给 --allow-real-api 且环境变量 EVAL_ALLOW_REAL=1（与 eval/runner.py 同口径）。
"""
from __future__ import annotations

import argparse, json, os, sys, uuid
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

CASES_PATH = Path(__file__).parent / "agent_cases.json"
OUTPUTS_ROOT = Path(__file__).parent / "outputs"
REPORT_ROOT = Path(__file__).parent / "report"


class AgentEvalError(Exception):
    """评测数据异常，消息为中文。"""
```

### 2.2 `load_agent_cases(path=CASES_PATH) -> list[dict]`

校验（任一不满足抛 `AgentEvalError`）：`schema_version == 1`；`cases` 非空且 **正好 3 条**；每条必须有 `id/title/goal/shots/aspect/lore_id`；`id` 不重复；`goal` 去空后非空；`shots` 是 1~4 的整数；`aspect` 为 `""` 或 `normalize_aspect(aspect)` 合法值（`from agent.brief import normalize_aspect`）；`lore_id` 必须是 `researcher.load_lore()` 里存在的 id（`from agent import researcher`）；`plan_terms` 若存在必须是 list[str]。

### 2.3 `check_case(case, *, mock=True, outputs_root=None, runs_root=None, chat_fn=None) -> dict`

```python
from agent import director, researcher, ui
from agent.runtime import AgentRuntime

def check_case(case, *, mock=True, outputs_root=None, runs_root=None, chat_fn=None):
    goal = str(case.get("goal") or "")
    work = Path(outputs_root) if outputs_root else (OUTPUTS_ROOT / "agent_tmp")
    run_base = Path(runs_root) if runs_root else (work / "_runs")
    out_dir = work / case["id"]
    run_base = run_base / case["id"]

    intent = director.parse_intent(goal, mock=mock, chat_fn=chat_fn)
    brief = ui._brief_from_intent(intent, "", mock=mock)
    runtime = AgentRuntime(runs_root=str(run_base), outputs_dir=str(out_dir), mock=bool(mock))
    card = runtime.prepare(brief)
    plan_text = ui.format_plan(card)
    summary = runtime.run()
    finals = [str(p) for p in (summary.get("finals") or []) if str(p)] or ([summary["final"]] if summary.get("final") else [])
    lore_id = str(((brief.extra or {}).get("lore") or {}).get("id") or "")
    shot_list = [dict(s) for s in (brief.shots or []) if isinstance(s, dict)]
    actual_shots = len(shot_list) if len(shot_list) >= 2 else 1
    ...
```

核对项（每项 `{"name", "ok", "detail"}`，**全部都要列出**，失败也要给出原因，不提前 return）：

| name | 判据 |
|---|---|
| `action_create` | `intent.action == "create"` |
| `shots` | `actual_shots == int(case["shots"])`；detail 写 `期望 3 张，实际 3 张` |
| `aspect` | `case["aspect"]` 为空 → ok True、detail「不限定」；否则 `str(brief.aspect or "") == case["aspect"]` |
| `lore` | `lore_id == case["lore_id"]` |
| `caption` | `want_caption` 为真时：组图（`len(shot_list)>=2`）→ 每张 `str(s.get("caption") or "").strip()` 都非空；单张 → `str(brief.caption or "").strip()` 非空；`want_caption` 假 → ok True |
| `plan_terms` | `plan_terms` 里每个词都在 `plan_text` 里（没有该项 → ok True） |
| `run_done` | `summary.get("status") == "done"` 且 `len(finals) == int(case["shots"])` 且每个 `Path(p).is_file()` |

返回：
```python
    checks = [...]
    return {
        "id": case["id"], "title": case.get("title", ""), "goal": goal,
        "ok": all(c["ok"] for c in checks), "checks": checks,
        "brief": {"scenario": brief.scenario, "aspect": str(brief.aspect or ""), "shots": actual_shots,
                  "lore_id": lore_id, "caption": str(brief.caption or "")},
        "finals": finals, "plan_text": plan_text, "error": str(summary.get("error") or ""),
    }
```
整体 `try/except Exception as exc` → 返回 `ok False` + 一条 `{"name": "exception", "ok": False, "detail": str(exc)}` 的记录（单条炸了不拖垮整个 eval）。

### 2.4 `run_eval(*, mock=True, case_id=None, outputs_root=None, report_root=None, chat_fn=None, write=True) -> dict`

- `run_id = f"agent_{datetime.now().strftime('%Y%m%d_%H%M%S')}"`（加 4 位 uuid 后缀防撞）；
- `out_root = Path(outputs_root) if outputs_root else OUTPUTS_ROOT`；每个 case 写到 `out_root / run_id / <case_id>/`（里面会有 `_mock/agent_..._01.jpg…`）；
- 只跑 `case_id` 指定的那条（找不到 → 抛 `AgentEvalError(f"没有这个案例：{case_id}")`）；
- report：`{"run_id", "created_at", "mock": bool, "totals": {"total", "passed", "failed"}, "cases": [...]}`；
- `write=True`：写 `Path(report_root or REPORT_ROOT) / run_id / report.json` 与 `report.md`，并把 `report["report_path"]`、`report["report_md"]` 写进返回值；
- `report.md` 格式（固定表头 + 每 case 一行 + 末尾总结果 + 每个失败项明细）：

```markdown
# 创作 Agent 三例 eval（演练 · 2026-12-31 11:30:00）

| 案例 | 结果 | 张数 | 画幅 | 梗卡 | 字幕 | 说明 |
|---|---|---|---|---|---|---|
| 例 1 · 异人之下诸葛青 · 竖图梗图 | ✅ 通过 | 1 | 3:4 | yiren_zhugeqing | 平A先手，你拿什么跟我打 |  |
...

总结果：3/3 通过（演练模式，mock 只证明链路和核对项，不代表画质）
```
  - 组图字幕列写「每张有字幕」；失败 case 在表后加 `## 失败明细` + `- <case>: <check.name> — <detail>`。

### 2.5 `main(argv=None) -> int`

- argparse：`--mock`（默认就是 mock；与 `--real` 二选一）、`--real`、`--allow-real-api`、`--case <id>`、`--out-root`、`--report-root`；
- `--real` 时必须 `--allow-real-api` 且 `os.getenv("EVAL_ALLOW_REAL") == "1"`，否则 `print("真实跑需要 --allow-real-api 且设置环境变量 EVAL_ALLOW_REAL=1"); return 2`（不发起任何请求）；
- 打印结果（每行：`✅/❌ <id> · <title>`；失败打印失败项的 detail）；最后一行 `总结果：x/y 通过`；
- 退出码：全过 → 0；有失败 → 1。

## 3. `.gitignore` + `eval/README.md`

- `.gitignore` 末尾加：
  ```
  # 116 号：创作 Agent eval 的运行产物不入库
  eval/outputs/agent_*/
  eval/report/agent_*/
  ```
- `eval/README.md` 末尾加一节 `## 创作 Agent 三例 eval（116 号）`：
  - 跑法：`py -3.13 eval/agent_eval.py --mock`、只跑一条 `--case mieba_zhapi`；
  - 说明 3 个 case（诸葛青竖图梗图 / 凡人边界大战组图 / 灭霸少描述组图）核对「张数 / 画幅 / 梗卡 / 字幕 / 计划关键词 / mock 出图张数」；
  - 报告位置 `eval/report/agent_<run_id>/report.{json,md}`；
  - `--real` 走同一脚本（要 `--allow-real-api` + `EVAL_ALLOW_REAL=1`），真实出图后的观感打分仍按 `rubric.md` / 豆包逐张看图（P4）。

## 4. 验收：新建 `tests/test_agent_eval.py`（≥ 10 条，全离线，tmp 目录；**不许写真实 `eval/outputs` / `eval/report` / `runs` / `outputs`**）

1. `load_agent_cases()` → 3 条，id 依次为 `zhugeqing_meme / fanren_bianjie / mieba_zhapi`，每条 `goal/shots/aspect/lore_id` 合法；
2. 坏数据校验（把临时 json 写到 tmp 再传 path，逐条）：`schema_version=2`、只给 2 条、重复 id、缺 `goal`、`shots=5`、`lore_id="nope"` → 全部抛 `AgentEvalError`；
3. `check_case(例 1, mock=True, outputs_root=tmp, runs_root=tmp)` → `ok True`，checks 里 7 项全 ok，`brief` 里 `aspect=="3:4"`、`lore_id=="yiren_zhugeqing"`、`shots==1`、`caption` 非空；
4. 例 2 → `ok True`，`shots==3`、`aspect=="16:9"`、`lore_id=="fanren_bianjie"`，`finals` 3 个都存在；
5. 例 3（少描述）→ `ok True`，`shots==3`、`aspect==""`、`lore_id=="meme_mieba_zhapi"`、字幕非空；
6. 反例：`lore_id` 改 `"nope"` → `ok False` 且 `lore` 项 ok False、其它项仍 ok；
7. 反例：例 2 的 `shots` 改成 1 → `shots` 项 False；`aspect` 改成 `"9:16"` → `aspect` 项 False；
8. 反例：`want_caption=True` 但把 goal 改成不带字幕/非梗图的一句 → （若这会让 wants_text False）`caption` 项 False；（按实际规则选一句确定不触发的，比如 `goal="画一只猫"` + `shots=1`，其余字段改成对得上的值）
9. `run_eval(mock=True, outputs_root=tmp_out, report_root=tmp_rep)` → `totals == {"total": 3, "passed": 3, "failed": 0}`；`tmp_rep/<run_id>/report.json` 存在且回读一致；`report.md` 含 3 个标题、「总结果：3/3 通过」；每个 case 的 `finals` 文件都在 `tmp_out/<run_id>/<case_id>/` 下；
10. `run_eval(..., case_id="mieba_zhapi")` → 只跑 1 条（`totals.total==1`）；`case_id="nope"` → 抛 `AgentEvalError`；
11. CLI：`main(["--mock", "--out-root", str(tmp_out), "--report-root", str(tmp_rep)]) == 0` 且 stdout 含「总结果：3/3 通过」；`main(["--real"])`（不设 `EVAL_ALLOW_REAL`、无 `--allow-real-api`）→ 返回 2、stdout 含「EVAL_ALLOW_REAL」，且 `tmp_out` 里没生成任何新文件；
12. 全量单测全绿（除已知 `test_style_lab_mock`）；`git status` 里不应出现 `eval/outputs/agent_*`、`eval/report/agent_*`（被 `.gitignore` 忽略，`git status --short` 看不到它们）；`outputs` 顶层 36 个文件不变；`trae_result.md` 写改动点 + 测试数。

## 5. 不要做的事

- 不改 `agent/` 下任何文件（本任务只新增 eval 用例/脚本/测试 + 改 README 与 .gitignore）；
- 不改 `eval/runner.py`、`eval/score.py`、`eval/cases.json`；
- 不真调 API / 不出网；`--real` 只是留好门，本任务验收全 mock；
- 不 commit / 不 push。