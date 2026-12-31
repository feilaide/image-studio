# 116 号交付：eval 三例固化（创作 Agent 能力边界评测）

status: success（`eval/agent_cases.json` 三例 + `eval/agent_eval.py`（对话链路 → 7 项核对 → report.json/md）+ `tests/test_agent_eval.py`；CLI 实测「总结果：3/3 通过」；1036 → **1048 tests**，唯一 error 仍是 `test_style_lab_mock` 缺 pytest）

## changed_files

| 文件 | 改动 |
|---|---|
| `eval/agent_cases.json`（新增） | 3 条案例：`zhugeqing_meme`（单张 / 3:4 / yiren_zhugeqing / 要字幕 / plan_terms 火球·风绳）、`fanren_bianjie`（3 张 / 16:9 / fanren_bianjie / 要字幕 / 韩立·银月）、`mieba_zhapi`（3 张 / 画幅不限定 / meme_mieba_zhapi / 要字幕 / 灭霸·扎啤），字段按任务书原样 |
| `eval/agent_eval.py`（新增） | `AgentEvalError`；`load_agent_cases()`（schema_version==1、正好 3 条、必填 id/title/goal/shots/aspect/lore_id、id 不重复、goal 非空、shots 1~4 整数、aspect 空或 `normalize_aspect` 合法、lore_id 必须在 `researcher.load_lore()` 里、plan_terms 为 list[str]）；`check_case()`（`director.parse_intent` → `ui._brief_from_intent` → `AgentRuntime.prepare/run`，固定 7 项 `action_create/shots/aspect/lore/caption/plan_terms/run_done`，失败也全列出，异常兜底成 `exception` 一项）；`run_eval()`（run_id = `agent_<时间>_<4位uuid>`，逐条写 `out_root/run_id/<case>/`，report.json + report.md，支持 `case_id`、找不到抛 `AgentEvalError`）；`_render_md()`（表头 + 每例一行 + 总结果 + 失败明细）；`main()`（`--mock` 默认 / `--real` 必须 `--allow-real-api` + `EVAL_ALLOW_REAL=1` 否则打印提示并 return 2；全过 0、有失败 1） |
| `.gitignore` | 末尾加 `# 116 号：创作 Agent eval 的运行产物不入库` + `eval/outputs/agent_*/`、`eval/report/agent_*/` |
| `eval/README.md` | 末尾新增「## 创作 Agent 三例 eval（116 号）」：两条跑法、三个 case 说明、核对项、报告位置、`--real` 门禁与 rubric 关系 |
| `tests/test_agent_eval.py`（新增） | **新增 12 条**：案例加载（3 条 id 顺序 + 字段合法）、坏数据 6 类（schema_version=2 / 只 2 条 / 重复 id / 空 goal / shots=5 / lore_id=nope）、例 1（ok + 7 项全 ok + 3:4 + lore + 单张 + 字幕 + scenario=meme）、例 2（ok + 3 张 + 16:9 + 3 个成品存在）、例 3（ok + 3 张 + 画幅空 + 梗卡 + 有字幕）、反例 lore 只该一项否、反例 shots/aspect、反例「画一只猫」只 caption 否、`run_eval` 全量（totals 3/3、json 回读一致、md 含 3 标题与「总结果：3/3 通过」、成品都在 `<run_id>/<case_id>/` 下）、单案例（total 1 / 不存在抛错）、CLI（`--mock` 返回 0 且含总结果；`--real` 无门禁返回 2、含 EVAL_ALLOW_REAL、tmp 无新文件） |

未改：`agent/` 下任何文件、`eval/runner.py`、`eval/score.py`、`eval/cases.json`；未 commit / push。

## 验收

1. `py -3.13 -m unittest tests.test_agent_eval` → **Ran 12 tests … OK**。
2. CLI 实测（产物写 `%TEMP%`）：三例全绿，`总结果：3/3 通过`，报告落 `report.json`。
3. 全量：`Ran 1048 tests in 147.264s`，`FAILED (errors=1)`，唯一 error = `test_style_lab_mock`（缺 pytest）；`outputs` 顶层仍 36 个文件；`git status --short` 中没有 `eval/outputs/agent_*`、`eval/report/agent_*`（已被忽略）。
4. 全程 mock / 离线：真实模式只有门禁分支，未发任何请求、未起服务。
