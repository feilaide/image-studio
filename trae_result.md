# 123 号交付：创作 Agent 联网查梗（researcher 接 Web 搜索 + 7 天缓存）

status: success（新增 `modules/web_search.py`（Bing 中文 HTML 解析，失败静默 `[]`）；`researcher.research` 新增 `web/force_web/search_fn/today` 参数，流程改为「缓存 → 本地梗库 → 联网检索 + LLM 提炼 → 模型凭记忆 → {}」；`LORE_SYSTEM` 改成「以检索结果为准、不许编造」；`format_card` 给 web 卡加来源行；`ui._brief_from_intent` 梗图场景 `force_web=True`。1126 → **1142 tests**，唯一 error 仍是 `test_style_lab_mock` 缺 pytest；`eval/agent_eval.py --mock` **3/3 通过**；**未真联网、未真调 API**）

## changed_files

| 文件 | 改动 |
|---|---|
| `modules/web_search.py`（新增） | `search_web(query, *, max_results=6, timeout=8.0)`：Bing 中文（`cn.bing.com/search`，桌面 UA + `Accept-Language: zh-CN`）→ `parse_results` 用正则抽 `li.b_algo` 里的 `h2 > a`（标题/href）、`<p>` 摘要、`news_dt` 日期；`_clean` 去标签/反转义/压空白/截 120 字；`_unwrap` 解 `bing.com/ck/a?...&u=a1<base64url>` 跳转链接；同 url 去重 → 截 `max_results`；异常 / 非 200 / 解析 0 条一律 `[]` 不抛 |
| `agent/researcher.py` | 新增 `CACHE_DIR`、`CACHE_TTL_DAYS=7` 与 `_cache_path/_cache_fresh/_read_cache/_write_cache`（sha1(query)[:12].json，坏文件/过期按 miss，命中卡带 `cached=True` 不改文件）；新增 `_search/_web_user_prompt/_web_card/_llm_card`；`research(text, *, mock, chat_fn, lore_path, web=None, force_web=False, search_fn=None, today=None)`：`web=None` → 自动 `not mock`；`force_web` 只在联网可用时生效；缓存读在被 `force_web` 时跳过（要新鲜细节），写始终保留；web 卡 `{sources: 检索 url 前 4 条, source:"web", checked_at}` 并写缓存；`force_web` 且本地命中时联网失败直接回本地卡（不降级成模型记忆）；`LORE_SYSTEM` 改写（以检索结果为准、不编造、sources 只能从结果里挑）；`format_card` 对 `source=="web"` 加「来源（联网检索 · 日期）：host1、host2」 |
| `agent/ui.py::_brief_from_intent` | 两处 `researcher.research(...)` 都加 `force_web=(kind == "meme")`（梗图真实模式下即使本地命中也会联网查新鲜细节；mock 仍不出网，本地命中照常返卡） |
| `.gitignore` | 追加 `data/meme_lore/cache/` |
| `tests/test_web_search.py`（新增） | **9 条**：解析 4（两个 `b_algo` → title/snippet/url/date、无标签残留；同 url 去重；`max_results=1` 截断；`/ck/a?u=a1…` 跳转链接还原）；`search_web` 5（正常 200 走 requests 且 params/headers 正确；抛异常 → `[]`；500 → `[]`；空页 → `[]`；空 query → 0 次请求） |
| `tests/test_researcher_web.py`（新增） | **7 条**：mock + search_fn → 0 次调用且 `{}`、本地命中仍返 lore；非 mock + 未命中 + 3 条检索 + fake chat → `source=="web"`、`sources` 为结果 url、`checked_at==today`、chat.user 含「今天是 X」「检索结果」与 3 个标题；`force_web` 三态（False → lore 且不搜；True+结果 → web；True+空结果 → 回 lore 且不调 chat）；未命中 + 空结果 → `source=="llm"`、`sources==[]`；缓存（二次调用 search/chat 不增加且 `cached=True`；改 10 天前 → 重新搜）；`format_card` 来源行；`ui._brief_from_intent`（monkeypatch research）meme → `force_web is True`、create → `False` |
| `tests/test_researcher.py` | 4 处「真实模式 LLM 回退」测试补 `web=False`（123 后默认会联网，不补会真打 Bing） |
| `tests/test_lore_wiring.py` | 2 处 `research` 调用补 `web=False`（同上） |

未改：`eval/agent_eval.py`、`eval/agent_cases.json`、`app.py`、`agent/auto.py`（其 research 调用只在组图分支且默认 `web=not mock` 已开启）、`data/meme_lore/lore.json`；未碰 `outputs/`、`runs/`、`data/last_refresh.txt`、`data/meme_db.json`；未 commit / push。

## 失败回退链（一句话）

**缓存（7 天内，`force_web` 跳过）→ 本地梗库 → 联网检索 + LLM 提炼（写缓存）→ 模型凭记忆 → `{}`**；其中 `force_web` 且本地已命中时，联网失败直接回本地卡，永远不比为真时更差。

## 验收

1. 定向：`py -3.13 -m unittest tests.test_web_search tests.test_researcher_web tests.test_researcher tests.test_lore_wiring` → **Ran 40 tests … OK**。
2. 全量：`Ran 1142 tests in 209.122s`，`FAILED (errors=1)`，唯一 error = `test_style_lab_mock`（缺 pytest）。
3. `py -3.13 eval/agent_eval.py --mock --out-root %TEMP%\acc123\out --report-root %TEMP%\acc123\rep` → **总结果：3/3 通过**。
4. 未真联网：全套测试 patch 了 `requests.get` / 注入 `search_fn`；跑完 `data/meme_lore/cache/` 不存在、`eval/outputs/model_ab_*` 为 0。
5. 真联网冒烟（1 条，免费）留给豆包验收时跑：`py -c "from modules import web_search; print(web_search.search_web('异人之下 诸葛青 火球 风绳'))"`。

## 遗留风险

- Bing HTML 结构随时可能变；解析 0 条就静默退回本地/模型记忆，不会报错但也不会提示「没搜到」。
- 缓存 TTL 7 天且按归一化 query 做 key：同一句话的细微改写会各自缓存；`force_web`（梗图场景）每次都真搜，只有非梗图场景吃缓存。
- 联网检索 + LLM 提炼在真实模式是 1 次 HTTP + 1 次 chat（比原来多 1 次网络与 1 次对话调用）；任何一步失败都静默降级。
- `format_card` 的来源行只在 `source=="web"` 时出现；本地梗卡与模型记忆卡不显示来源（避免误导）。
- 未做搜索结果的相关性过滤（交给 LLM 用「与梗无关就输出 {}」判断）。
