# 115 号交付：自动创作 CLI（`agent.auto`）支持组图——分镜 + 梗卡 + 字幕 + 画幅

status: success（`python -m agent.auto --topic "帮我做一组3张16:9的凡人修仙传边界大战宣传图…"` 现在一次出 **3 张成套组图**，manifest/终端清单列出分镜与整组成品；单张旧路径完全不变；1021 → **1036 tests**，唯一 error 仍是 `test_style_lab_mock` 缺 pytest）

## changed_files

| 文件 | 改动 |
|---|---|
| `agent/auto.py` | ① 顶部 import 加 `researcher, series_director`；② 新增 `_shot_count(goal, shots)`（显式 2~4 优先、>4 收到 4、`1`=强制单张、0/空 从文字认「一组/3 张/组图」）；③ `build_brief(..., shots=0, mock=True)`：先算 `goal` / `aspect_value`，`count>=2` 走**组图自由创作**（`scenario="create"`、`inputs=[]`、`max_images=count`、`max_seconds=300`、`budget=min(2.0, 0.2*count)`、`researcher.research` + `series_director.make_shots` 写进 `shots`、`extra["lore"]`、只说显式风格不套轮换），否则走原单张逻辑（字段与 `aspect` 行为不变）；④ `run_batch(..., shots=0)`：item 新增 `shot_count/finals/storyboard`，**预算闸门挪到 build_brief 之后按张数算**（`est = unit * 张数`）、组图不跑 concept 闸门、运行后取 `summary["finals"]`（缺则回退 `final`）并校验每个文件、组图额外记 `shots` 行；⑤ `format_plan` / `format_manifest` 在「风格」后插「分镜：N 张」，manifest 再追加一行「分镜：1.封面《字幕》 2.展开《字幕》…」，末尾成品列表把每条 `finals` 全铺开；⑥ CLI 新增 `--shots`（0=自动认、1=强制单张）并透传 |
| `tests/test_agent_auto_series.py` | **新增 14 条**：build_brief 7（3 张组图字段 + 凡人梗卡；灭霸梗图组图；`shots=2` + 竖图 → 2 张/3:4/诸葛青卡；`shots=1` 强制单张；`shots=5` 收到 4；非组图文字旧行为不变；`mock=False` 透传给 `research` 与 `make_shots`）、run_batch 5（整组 done + 3 成品 + storyboard/shots + `totals["images"]>=3` + manifest 落盘可读；预算闸门按张数：0.2 时组图 skipped、单张 done；`format_manifest` 含「分镜：3 张」「封面」「成品（已进作品库 outputs/）」与 3 个文件名；`format_plan` 含「分镜：3 张」「预估 ¥0.36」；单张 plan 无「分镜：」）、CLI 2（组图 stdout 含「分镜：3 张」「成品」；单张 stdout 不含「分镜：」） |

未改：`agent/ui.py` / `runtime.py` / `planner.py` / `promptsmith.py` / `critic.py` / `series_director.py` / `researcher.py` / `brief.py` / `director.py` / `app.py`；组图分支不挑样例底图、不套 `DEFAULT_STYLE_ROTATION`、不跑 concept 闸门；未 commit / push。

## 验收

1. `py -3.13 -m unittest tests.test_agent_auto_series` → **Ran 14 tests … OK**；`tests.test_agent_auto` 18 条旧用例仍全绿。
2. 全量：`Ran 1036 tests in 68.476s`，`FAILED (errors=1)`，唯一 error = `test_style_lab_mock`（缺 pytest）；outputs 顶层仍 36 个文件。
3. 全程 mock、离线：`mock=True` + 临时 `outputs_dir/runs_root`，CLI 用例也只跑演练模式；未调真实 API、未起服务。
