# 112 号交付：critic 审梗口径（单张看梗落地 / 组图按本张分镜评）

status: success（评审提示里现在有「梗要素卡 + 梗要点 + 画面要有 + 梗落地口径」，intent 维度可按梗落地打分；组图逐张用「本张分镜 + 本张字幕」的 brief 评审，整组 brief 不被改；988 → **997 tests**，唯一 error 仍是 `test_style_lab_mock` 缺 pytest）

## changed_files

| 文件 | 改动 |
|---|---|
| `agent/critic.py` | 新增 `_lore(brief)`（读 `extra["lore"]`，缺/坏/空壳 → `{}`）与 `_shot(brief)`（读 `extra["shot"]`，index/total 容错，空 → `{}`）；`build_review_messages` 在「创意概念」块之后、`后期字幕` 之前插入：① 有 shot → 「本张是组图中的第 i/n 张「标题」：本张要画的是——…」+「组图评审口径：只评这一张…」；② 有 lore → 「梗要素卡：《…》—— …」+「梗要点：…」+「画面要有：…」+「字幕备选：…」+ 口径行（组图用「梗落地口径（组图）：至少 1 个主要元素…」，单张用「一半以上才算落地…」，都点名 intent 1~2 分规则） |
| `agent/runtime.py` | `_handle_series` 逐张评审改用 `Brief.from_dict(brief.to_dict())` 克隆的 `shot_brief`：`goal` 追加「；本张分镜：标题——visual」、`caption/caption_style/wants_text` 换成本张、`extra` 去掉 `concept` 保留 `lore` 并新增 `shot{index,total,title,visual,caption}`；整组 `self.brief` 不动 |
| `tests/test_critic_lore.py` | **新增 9 条**：单张带 lore（含梗卡/画面要有/梗落地口径/intent 1~2 分，不含组图口径）、无 lore 回归一字不差、组图 shot+lore（第 2/3 张、标题、银月偷瞄、组图口径、不含「一半以上」、后期字幕仍在）、shot 无 lore、`_lore`/`_shot` 防御与不抛；运行时 3 条（逐张 fake reviewer 收到 index 1/2、total 2、本张字幕、无 concept 有 lore、goal 含「本张分镜」、caption_style=subtitle；原 brief 未被改；第 2 张评审不通过只影响该张、finals 仍 2 张）；单张路径梗卡仍在 1 条 |

未改：`WEIGHTS` / `PASS_LINE` / `RUBRIC_LINES` / `HARD_LABELS` / `parse_verdict`、`promptsmith` / `researcher` / `series_director` / `planner` / `ui`、单张三条 handler 的评审调用；未 commit / push。

## 验收

1. `py -3.13 -m unittest tests.test_critic_lore` → **Ran 9 tests … OK**。
2. 全量：`Ran 997 tests in 84.959s`，`FAILED (errors=1)`，唯一 error = `test_style_lab_mock`（缺 pytest）；outputs 顶层仍 36 个文件。
3. 全程 mock / 离线：评审走注入的假 reviewer 或 `mock=True`，未调真实 VLM、未起服务。
