# 114 号交付：重画第 N 张（单张计划 → 确认 → 覆盖回组图那一张）

status: success（「重画第 2 张（银月换成偷瞄的表情）」→ 排一个单张计划等确认；点「▶ 就按这个做」只跑 1 张并覆盖 `finals[N-1]`，其它张字节不变；重画不新增创作记忆；1011 → **1021 tests**，唯一 error 仍是 `test_style_lab_mock` 缺 pytest）

## changed_files

| 文件 | 改动 |
|---|---|
| `agent/ui.py` | ① `_shot_edit_reply(..., mock_flag: bool = False)`；`redraw` 分支由「还没接上」改成**排单张计划**：用 `state["intent"]` 快照重建 `Intent`（`concept={}`）+ `_brief_from_intent(..., mock=mock_flag)` → `goal` 改写为「原 goal；只重画第 N 张：本张 visual」+ 补充要求、`shots=[]`、`max_images=1`、继承本张 `caption/caption_style`、`extra` 去 `concept` 保 `lore` 并覆盖 `raw/extra_text/compose_prompt` → `moderation.check_brief` → `AgentRuntime.prepare` → `remember_runtime`，回复「只重画第 N 张（其他 M 张不动）——我打算这么干…」，`new_state` 继承 `finals/shots/lore/image/result` 并写 `replace_shot=index`、`session/plan/intent/style/hards/concept`；② `_on_chat` 调用处传 `mock_flag`；③ `_on_go` 新增替换块：`done && replace_shot` 时把 `summary["final"]`（叠好字的成品）覆盖到 `finals[N-1]`、删掉 outputs（含 `_mock`）里这次单张的临时成品、写回 `shots[N-1].image/raw/passed/score`，贴 1 张新图 + 「第 N 张重画好了，已替换原来那一张（其他张没动）。」+ `SERIES_NEXT_STEP`；结尾 state 走 `replace_shot=0`、`replaced=N`，**不覆盖**组图的 `finals`；④ 组图成功时把分镜 `visual/title` 合并进 `state["shots"]`（重画要用本张画面）；⑤ `_on_go_with_memory` 在 `state["replaced"]` 时不写创作记忆 |
| `tests/test_redraw_shot.py` | **新增 10 条**：计划 5（回复文案 + `replace_shot==2` + `finals` 不变 + 确认按钮可见；brief 的 goal 含「只重画第 2 张」与补充要求、`shots==[]`、`max_images==1`、继承字幕、有 lore 无 concept；排计划不动图字节；越界「第9张重画」提示「这组只有 3 张」且 state 原样；`第2张重画` 空补充也能排计划且 goal 含本张 visual）、确认 3（只换第 2 张、其余两张字节不变、`shots[1].image==finals[1]`、`raw` 存在且不同、`finals` 仍 3 个、`replace_shot==0`/`replaced==2`、最后一张图 == finals[1]、文案含「第 2 张重画好了」与「第 2 张字幕改成」、outputs 里 jpg 仍 3 张；重画后再改字幕成功且字节再变；连做「重画第 2 张」→「重画第 3 张」只换第 3 张）、记忆 2（重画后 `memory_now == []`；普通组图仍新增 1 条） |
| `tests/test_shot_edit.py` | 113 的 `test_redraw_not_implemented` 改为 `test_redraw_now_plans_single_shot`（114 起回「只重画第 2 张」+ `replace_shot==2`），并把 `AgentRuntime` patch 到临时目录，避免写真实 `runs/` |

未改：`series_director.py` / `critic.py` / `promptsmith.py` / `planner.py` / `researcher.py` / `director.py` / `brief.py` / `runtime.py`（重画走既有单张管线，没有新 step）；`_tweak_reply` / `_tweak_intent` / caption 分支原样；未 commit / push。

## 验收

1. `py -3.13 -m unittest tests.test_redraw_shot tests.test_shot_edit` → **Ran 24 tests … OK**。
2. 全量：`Ran 1021 tests in 79.302s`，`FAILED (errors=1)`，唯一 error = `test_style_lab_mock`（缺 pytest）；outputs 顶层仍 36 个文件；`runs/` 目录数跑前跑后一致（181），测试不再写真实 runs/。
3. 全程 mock、离线：`AgentRuntime(mock=True)` + 临时 runs/outputs；未调真实 API、未起服务。
