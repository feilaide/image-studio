# 113 号交付：组图看全 / 会话记住整组 / 「第 N 张字幕改成…」立即生效

status: success（组图跑完一次贴出全部成品、state 记住 `finals/shots/lore`、说「第 2 张字幕改成「…」」本地 PIL 重叠立即生效、不重新出图不花钱；997 → **1011 tests**，唯一 error 仍是 `test_style_lab_mock` 缺 pytest）

## changed_files

| 文件 | 改动 |
|---|---|
| `agent/runtime.py` | `_handle_series`：有字幕时先把**没叠字的底图**存成 `shot_{i}_raw`，再在它上面叠字幕另存 `shot_{i}`；`rows` 新增 `raw` 与 `caption_style`（无字幕时 `raw == image`）；生成/评审逻辑未动 |
| `agent/series_director.py` | 新增 `SHOT_NUM_CN` / `SHOT_EDIT_REDRAW_WORDS` / `SHOT_EDIT_CAPTION_WORDS` / `_SHOT_REF` / `_SHOT_TRIM` / `_CAPTION_SET` 与 `parse_shot_edit`（找「第 N 张」→ 数字或中文数字；重画词优先；再认字幕词，`改成/改为/换成/变成/换为/写作/写为/写` 取其后文字并去引号，没有就取「第 N 张」之后剩余文字并删词；都不命中 → `None`） |
| `agent/ui.py` | 新增常量 `SERIES_NEXT_STEP`（组图的「改第 N 张」用法）；`_on_go`：`done` 时按 `finals` 贴**整组**（>1 张一次贴全）并给 `SERIES_NEXT_STEP`，失败分支与单张分支行为不变；state 结尾在 `len(finals) > 1` 时记 `finals` / `shots` / `lore`；新增 `SHOT_EDIT_NONE_REPLY` 与 `_shot_edit_reply`（校验无组图上下文 / 序号越界 / redraw 未支持 / 空字幕追问 / 底图缺失；成功时从 `raw` 重叠、覆盖 `finals[index-1]`、同步 `shots[index-1].caption`、贴新图、返回 10 元组）；`_on_chat` 在⓪打字确认之后、`_tweak_intent` 之前接 `parse_shot_edit` |
| `tests/test_shot_edit.py` | **新增 14 条**：规则版 4（4 个字幕样例含「没有改成」的口语式、两个 redraw、3 个 `None`、空字幕值为空）、底图 2（2 张带字 → 每行有 `raw` 且与 `image` 像素不同、`caption_style=subtitle`；无字 → `raw == image`）、对话 8（`_on_go` 贴 3 张 + 文案含「第 2 张字幕改成」+ state 记全组 + `lore.id`；单张仍 1 张且含「再暖一点」；改第 2 张只变那张、第 1 张字节不变、`finals`/`lore` 不变；连改两次都成功；越界提示「这组只有 3 张」且 state 不变；无上下文提示「没有一组图可以改」；空字幕追问「要改成什么」；`第2张重画` 回「还没接上」且 state 不变） |

未改：`planner.py` / `promptsmith.py` / `critic.py` / `researcher.py` / `director.py` / `brief.py`、`_handle_series` 的生成与评审、`_tweak_reply` / `_tweak_intent` 分支；「重画第 N 张」未实现（按任务书留给 114）；未 commit / push。

## 验收

1. `py -3.13 -m unittest tests.test_shot_edit` → **Ran 14 tests … OK**。
2. 全量：`Ran 1011 tests in 63.898s`，`FAILED (errors=1)`，唯一 error = `test_style_lab_mock`（缺 pytest）；outputs 顶层仍 36 个文件（测试全部写临时目录）。
3. 全程 mock、离线：`AgentRuntime(mock=True)` + 临时 runs/outputs；未调真实 API、未起服务。
