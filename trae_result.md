# 108 号交付：组图（series）—— `Brief.shots` 契约 + `series.render` + 整组交付

status: success（`shots` 给 2–4 张分镜就能一次 run 出整组，单张可带自己的字幕；单张失败不中断、整组交付 `finals`；936 → **949 tests**，唯一 error 仍是 `test_style_lab_mock` 缺 pytest；全程 mock，未调 API）

## changed_files

| 文件 | 改动 |
|---|---|
| `agent/contracts.py` | `Brief` 加 `shots: list[dict]`（`{title?, visual, caption?, caption_style?, extra?, style?, size?}`） |
| `agent/brief.py` | 新增 `SHOT_LIMITS=(2,4)`、`normalize_shots`（只留 dict、title≤12 / visual≤400 / caption≤60 / extra≤200、样式非法回落 subtitle、**visual 为空抛「组图第 N 张缺少画面描述」**）；`validate_brief` 校验 2–4 张且不超过 `max_images`；`brief_summary` 追加「｜组图 N 张」 |
| `agent/planner.py` | 新增 `SERIES_SCENARIOS=("style","meme","create")`；`plan()` 在能力检查后若有 ≥2 shots 直接返回 `[series.render, deliver]`（非三场景抛 `PlannerError`）；`estimate()` 对 `series.render` 按张数 N 累加张数/成本/时延（不往 `policy.CAPABILITIES` 加，能力表仍 10 项） |
| `agent/runtime.py` | handlers 注册 `series.render → _handle_series`；**新增 `_handle_series`**（逐张编译 prompt、去掉整组 `concept` 避免每张重复同一段创意、可按 `shot["style"]/["size"]` 覆盖、有 caption 就本地叠字后再存、逐张 critic、单张异常只记一行继续）；`_handle_deliver` 支持整组（`agent_{run_id}_{style}_01/02/03.jpg`，对照图仍只对第 1 张，mock 仍落 `_mock/`）；`summary()` 加 `finals` / `shots`；`plan_card()` 加 `shots` |
| `agent/ui.py` | `format_summary`：`done` 且 `finals` 多于 1 张时显示「成品：N 张（xxx.jpg 等）」，单张不变 |
| `tests/test_series.py` | **新增 13 条**：校验 4（3 张通过 / 第 2 张缺 visual / 5 张 / 超 max_images）、计划 3（两步 + estimate 3 张 ¥0.36 / color 拒绝 / 无 shots 老行为不变）、运行时 5（style 3 张含第 2 张字幕 + 文件名 `_01/_02/_03`、create 0 输入、meme 0 输入、中间一张失败、全失败）、`format_summary` 1 |

未动：单张各 handler 逻辑（`_handle_style` 仅保留 105 的 size 传递）、`outputs/` 现有 36 个文件、UI 组图入口（109+）；未 commit / push。

## 验收

1. `py -3.13 -m unittest tests.test_series` → **Ran 13 tests … OK**。
2. 全量：`Ran 949 tests in 63.461s`，`FAILED (errors=1)`，唯一 error = `test_style_lab_mock`（缺 pytest）；outputs 顶层仍 36 个文件，仓库内无 `outputs/_mock/`。
3. 全程 mock：runtime `mock=True` + 临时 runs/outputs；未起服务、未调真实 API。
