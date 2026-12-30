# 111 号交付：梗卡接入创作链（单张 / 组图都吃梗 + 计划卡「我理解的梗」+ 真实模式默认读梗）

status: success（`Brief.extra["lore"]` 单张组图都挂上；`promptsmith` 构图/编译素材带「梗要点 / 画面要有」；有字幕诉求时自动从 `lore.captions` 取一条；计划卡顶部先解释「我理解的梗」；`researcher` / `series_director` 真实模式默认走方舟 chat，mock 永不出网；974 → **988 tests**，唯一 error 仍是 `test_style_lab_mock` 缺 pytest）

## changed_files

| 文件 | 改动 |
|---|---|
| `agent/researcher.py` | 引入 `from modules import ark_chat`；`research` 未命中时 `if mock: return {}`，`caller = chat_fn or ark_chat.call_ark_chat`，`None` / 异常 / 解析失败 / 无 title → `{}`；docstring 写明「mock 永不出网，真实模式默认方舟 chat，失败静默回空卡」 |
| `agent/series_director.py` | 引入 `ark_chat`；`caller = chat_fn or (None if mock else ark_chat.call_ark_chat)`，`if caller is not None` 才走模型（失败/不足仍回退规则版） |
| `agent/ui.py` | `_brief_from_intent`：梗卡**无条件**算一次并挂进 `extra["lore"]`（组图分支复用，不再重复调用）；`wants_text` = 字幕/配字/文案/标题/加字等词或 `kind=="meme"`；有 lore + wants_text + 非 `no_text` 时 `caption = lore.captions[0][:60]`；`Brief(...)` 补 `caption` / `caption_style="subtitle"` / `wants_text`；`format_plan` 在「创意」块**之前**插入 `researcher.format_card(card["lore"])`（无 lore 输出与之前一字不差） |
| `agent/promptsmith.py` | 新增 `_lore(brief)`；`rule_compile` 的 composition 追加「梗要点：…」「画面要有：…」；`_user_prompt` 追加一行「梗要素卡：《…》—— …；要点：…；画面要有：…；字幕备选：…」（≤300 字，空字段跳过） |
| `agent/runtime.py` | `_handle_series` 的 `sub.extra` 同时剔除 `concept` 与 `lore`（组图已落到每张 visual，避免每张重复）；`plan_card()` 新增 `"lore"` |
| `tests/test_lore_wiring.py` | **新增 13 条**：单张吃梗 4（诸葛青字幕、无字幕词不硬塞、meme 自动取、`no_text` 清空）、promptsmith 3（构图含「梗要点/画面要有」、无梗回归不变、`_user_prompt` 含梗卡行）、runtime 2（create+lore+caption 四步跑通且计划卡/`format_plan` 有「我理解的梗」、组图编译时 `extra` 已无 `lore`/`concept`）、真实模式兜底 3（research `None`→`{}` / JSON→llm 卡、make_shots `None`→规则版 / JSON→按 title 解析）、对话回归 1（一句「一组3张」同时出「我理解的梗」与「分镜（3 张）」） |
| `tests/test_researcher.py` / `tests/test_series_director.py` / `tests/test_agent_ui.py` / `tests/test_aspect.py` / `tests/test_create_scenario.py` | 跟随新签名/新默认：`research` 真实模式用例改 patch `ark_chat.call_ark_chat`；mock=False 的 UI 用例补 patch `agent.ui.researcher.research`；`_brief_from_intent` 调用补 `mock=True`，保证测试永不出网 |

未改：`agent/critic.py`（审梗在 112）、`_handle_series` 的生成/评审逻辑（只动 `sub.extra` 那一处）；未 commit / push。

## 验收

1. `py -3.13 -m unittest tests.test_lore_wiring` → **Ran 13 tests … OK**。
2. 全量：`Ran 988 tests in 38.941s`，`FAILED (errors=1)`，唯一 error = `test_style_lab_mock`（缺 pytest）；outputs 顶层仍 36 个文件。
3. 零出网：所有真实模式用例都 patch 了 `ark_chat.call_ark_chat`（或 `agent.ui.researcher.research`），未发真实请求、未起服务。
