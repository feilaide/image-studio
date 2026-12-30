# 110 号交付：套图导演 + 对话接线（「来一组/3 张」→ 自动写分镜 → 计划卡分镜表）

status: success（一句话里的「一组/3 张」被识别成组图张数，套图导演写出 2–4 张分镜，计划卡展示「分镜（N 张）」；960 → **974 tests**，唯一 error 仍是 `test_style_lab_mock` 缺 pytest；全程 mock）

## changed_files

| 文件 | 改动 |
|---|---|
| `agent/series_director.py` | **新增**：`SERIES_HINT_WORDS`、`SERIES_SYSTEM`、`detect_shots`（「三张/3张/3 张」优先，只有「组图/一组/套图」按 3；「一张/画个海报」→0）、`make_shots`（规则版确定性产出 封面／展开／反转／收尾，吃 concept.hook/visual 与梗卡 points/must_include/captions；LLM 版解析 JSON 数组，乱码/异常回退规则版，数量不足用规则版补齐）、`_extract_array` / `_clean_shots` |
| `agent/director.py` | `Intent` 加 `shots: int = 0`（`to_dict` 同步）；`INTENT_SYSTEM` 加 `shots` 字段与同义说明；`intent_from_rules` 用 `series_director.detect_shots`；`intent_from_json` clamp 0~4 再回落文本识别 |
| `agent/ui.py` | `_brief_from_intent(..., *, mock=False)`：`shots>=2` 且场景 ∈ create/meme/style 时先 `researcher.research` 再 `series_director.make_shots`，`max_images = max(base, n)`；`_on_chat` / `_tweak_reply` 传 `mock=bool(mock_flag)`；`format_plan` 在「计划」与 steps 之间插入「**分镜（N 张）**：1. 封面｜画面：…｜字幕：…」（无 shots 时输出与之前一字不差） |
| `agent/runtime.py` | `plan_card()` 的 `shots` 每项补 `visual`（截 60 字），保留 title / caption |
| `tests/test_series_director.py` | **新增 14 条**：张数识别 1、分镜生成 5（规则版 3 张 + 通过校验 / 梗卡落地（灭建国、扎啤杯/小浣熊）/ count=1→2 与 4 张收尾 / LLM 数组解析 / 乱码与异常回退）、导演意图 3（规则 / JSON / 无组图词）、Brief 与计划卡 3（3 张 → `series.render`、无 shots 保持单张、plan_card.shots 带 visual）、对话接线 2（「3 张」出分镜表、单图流程无「分镜」） |

未改：108 的 `_handle_series` / `_handle_deliver`、`auto.py`、critic 审梗与「改第 N 张」；未 commit / push。

## 验收

1. `py -3.13 -m unittest tests.test_series_director` → **Ran 14 tests … OK**。
2. 全量：`Ran 974 tests in 27.508s`，`FAILED (errors=1)`，唯一 error = `test_style_lab_mock`（缺 pytest）；outputs 顶层仍 36 个文件。
3. 全程 mock：`_on_chat` 走 mock=True 规则路径、套图导演只走规则版；未起服务、未调 API。
