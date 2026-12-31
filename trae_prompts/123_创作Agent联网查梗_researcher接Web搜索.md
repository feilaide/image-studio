# 123 — 创作 Agent 联网查梗：researcher 接 Web 搜索（热点/梗的「事实依据」不再只靠用户描述或模型记忆）

> 用户原话（2026-12-31）：「不是被火球轰，是他的技能一个火球，一个风绳 cd 贼短，打起来有些人又专门跪着，**你要让 agent 有结合热点信息的能力啊，不能纯靠我的描述走，ai 不上网怎么行**」。
> 现状：`agent/researcher.py::research` 只有两步——本地 `data/meme_lore/lore.json` 别名命中 → 卡；没命中 → 把用户原话丢给 `ark_chat` 凭记忆写卡（`LORE_SYSTEM` 还写着「只依据你确知的公开热梗」）。模型知识停在 2025 年、梗库只有 3 条人工条目 → **新梗查不到、老梗细节靠不住**（诸葛青「对手专门跪着」的细节此刻梗库里就没有，121 只能先人工写死）。
> 本任务：给 researcher 加**联网检索**（`modules/web_search.py` 搜 Bing 中文 → 抓标题/摘要/链接/日期 → LLM 依据检索结果提炼梗要素卡，带 sources 与检索日期 → 本地缓存 7 天复用），真实模式默认开启，mock 永不出网。
> **离线单测（patch requests / fake search_fn）；验收不真联网、不真调 API**（真联网冒烟由豆包验收时单独跑 1 条，免费）。不 commit / 不 push。依赖 122 已验收。

---

## 0. 事实锚点

- `agent/researcher.py`（全文 172 行）：`LORE_SYSTEM`（21–27 行，旧提示「只依据你确知的公开热梗；拿不准输出 {}」）；`load_lore/match_lore/lore_card`；`research(text, *, mock=False, chat_fn=None, lore_path=None)`（112–148 行：本地命中→`lore_card(entry)`（`source:"lore"`）；`mock → {}`；否则 `caller(LORE_SYSTEM, f"用户说：{text}")` → 解析 → `source:"llm"`，`sources: []`）；`format_card(card)`（151 起：标题/gist/要点/画面要有/字幕备选）。
- `agent/ui.py::_brief_from_intent`：`lore = researcher.research(goal, mock=bool(mock))`（118 后还有 raw 兜底）。`kind = intent.scenario`。
- `modules/trending.py`（requests 抓热榜，有 UA/超时写法可参考）；`modules/event_research.py`（requests.get 抓网页正文的写法可参考）；`requests` 已是项目依赖。仓库**没有**现成 web 搜索模块。
- `data/meme_lore/lore.json`（顶层 `version/updated/entries`）；`data/` 下运行期文件不进库（`data/last_refresh.txt`、`data/meme_db.json` 已是先例）。
- 现状测试数：122 验收后的全量数，唯一已知 error `test_style_lab_mock`。

---

## 1. 新建 `modules/web_search.py`（纯 HTTP + 标准库解析，失败静默）

```python
def search_web(query: str, *, max_results: int = 6, timeout: float = 8.0) -> list[dict]:
    """中文网页搜索 → [{"title","snippet","url","date"}]；任何异常/解析失败返回 []。"""
```

- 主源：Bing 中文 HTML（`https://cn.bing.com/search?q={quote(query)}&setlang=zh-CN&count={max_results}`，带桌面 UA + `Accept-Language: zh-CN`）。
- 解析：标准库 `html.parser`（或 regex）抓结果块（`<li class="b_algo">` 里的 `h2 > a`（标题/href）与摘要 `<p>`），去 HTML 标签/空白；`title` 与 `snippet` 各截 ≤120 字；`url` 去 Bing 跳转前缀（若 `href` 是 `https://www.bing.com/ck/...&u=a1...` 形式，解出真实 URL 的 base64/`a1` 载荷；解不出就留原链接）；`date` 能抓到就填否则 `""`。
- 去重（同 url 只留一条）→ 截到 `max_results`。
- 任何异常（requests 异常/超时/非 200/解析 0 条）→ `[]`，**不抛**。
- 不引新依赖；不要把 `requests.get` 写死成不可 patch 的形式（测试 `patch("modules.web_search.requests.get")` 要能拦住）。

## 2. `agent/researcher.py` 联网检索 + 缓存

### 2.1 缓存

- 目录：`data/meme_lore/cache/`（不存在自动建）；文件：`<sha1(归一化 query 文本)[:12]>.json`。
- 内容：`{"query": 原文, "date": "YYYY-MM-DD", "card": {...}}`。
- TTL：7 天（按 `date` 与今天比较）；读缓存坏了/过期按 miss 处理，不抛。
- `.gitignore` 增 `data/meme_lore/cache/`。

### 2.2 `research()` 新签名与流程

```python
def research(text, *, mock=False, chat_fn=None, lore_path=None,
             web=None, force_web=False, search_fn=None, today=None) -> dict:
```

- `web`: `None` → 自动 = `not mock`（mock 永不出网）；传 `False` 强制不走网。
- `search_fn`: 测试注入；缺省 `modules.web_search.search_web`（在函数里 import，patch 友好）。
- `today`: 测试注入日期字符串；缺省 `date.today().isoformat()`。

流程：
1. `text` 空 → `{}`。
2. **缓存**（仅 `web` 且 `not mock`）：命中未过期 → 返回缓存卡（`card["cached"]=True` 可加在返回副本上，不改缓存文件）。
3. **本地梗库**：`match_lore` 命中且**不是 `force_web`** → 照旧 `lore_card(...)`（`source:"lore"`）。
4. `mock` → `{}`。
5. **联网检索**（`web` 且未命中缓存）：`results = search_fn(text)`（≤6 条，任何异常按 `[]`）。
   - 有结果 → 调 LLM 提炼：system 用改过的 `LORE_SYSTEM`（见 2.3），user 拼：
     ```
     今天是 {today}。请依据下面的网页检索结果（标题｜摘要｜链接｜日期）提炼这条热梗：
     1. {title}｜{snippet}｜{url}｜{date}
     ...
     用户说：{text}
     ```
     解析出 JSON 卡 → `{"id":"","title", "gist","points","must_include","captions","sources":[检索结果 url 前 4 条], "source":"web", "checked_at": today}`；写缓存。title 为空视为无效，走下一步。
   - 无结果 / LLM 失败 / 卡无效 → **回退旧逻辑**（`caller(LORE_SYSTEM, f"用户说：{text}")`，`source:"llm"`）。
6. `force_web=True` 且联网卡失败 → 若有本地命中，**回退返回本地卡**（永远不比为真时更差）。

### 2.3 提示词

- `LORE_SYSTEM` 改写：加字段 `"sources":["来源链接 1", ...]`；规则改成：
  - 「优先依据给你的『网页检索结果』里的信息（玩家原话、梗的出处、技能机制细节），**不要凭空编造检索结果里没有的剧情**；检索结果和你的旧知识冲突时以检索结果为准。」
  - 「拿不准或检索结果与这条梗无关 → 输出空对象 {}，不要硬凑。」
  - 「sources 填你实际用到的链接（只能从给到的结果里挑）；不低俗、不涉政、不出现真人明星与真实品牌 logo。」
  - 保留原 JSON 字段（title/gist/points/must_include/captions）。

### 2.4 `format_card`

- 卡 `source == "web"` 且有 `sources` → 末尾加一行 `- 来源（联网检索 · {checked_at}）：{host1}、{host2}`（`urllib.parse.urlparse` 取 host）；`source=="lore"/"llm"` 不加（老行为不变）。

### 2.5 `ui._brief_from_intent` 接线

- 变成：`lore = researcher.research(goal, mock=bool(mock), force_web=(kind == "meme"))`；raw 兜底那次同理（`force_web=(kind == "meme")`）。
- 含义：**梗图场景（meme）在真实模式下，即使本地梗库命中也会去联网查一次新鲜细节**（补像「对手专门跪着」这种梗库没有的原话）；其他场景命中本地就不搜；本地不命中时任何场景都会走联网（第 5 步）。
- `auto.py::build_brief` 同理（走 `researcher.research` 的地方传 `force_web=(… scenario=="meme")` 或至少默认 `web` 开启）。

## 3. 测试（全部离线：patch requests / fake search_fn / fake chat_fn / tmp cache）

新建 `tests/test_web_search.py`：
1. 用一段固定的 Bing 结果 HTML（自写小片段即可：两个 `li.b_algo`，含 `h2 a`、`p` 摘要、`cite`）→ `search_web("test")` 解析出 title/snippet/url，条数 ≤ max_results，无 HTML 标签残留。
2. `requests.get` 抛异常 / 返回 500 / 返回空 HTML → `[]` 不抛。
3. 去重：两条同 url 只留一条。
4. `max_results=1` 截断生效。
5. Bing 跳转链接（`/ck/a?...&u=a1...`）能被还原（或至少不报错、保留原串）——按 Trae 实现的解码方式写断言。

新建 `tests/test_researcher_web.py`：
6. `mock=True` + 传了 `search_fn` → **0 次调用**、返回 `{}`（本地命中仍返 lore 卡）。
7. 非 mock、本地未命中、fake search 返回 3 条、fake chat 返回合法 JSON → 卡 `source=="web"`、`sources` 为结果里的 url（≤4）、`checked_at==today`；**fake chat 收到的 user 里含「今天是 {today}」「检索结果」与 3 条标题**。
8. 本地命中诸葛青：`force_web=False` → 返回 lore 卡且 search_fn 未被调；`force_web=True` + fake search + fake chat → 返回 web 卡；`force_web=True` 但 search 返 `[]` → 回退返回 lore 卡（source=="lore"）。
9. 本地未命中 + search 返 `[]` → 走旧 LLM 逻辑：`source=="llm"`、`sources==[]`。
10. 缓存：同 query 第二次调用（tmp cache 目录，monkeypatch cache 路径）→ search_fn / chat_fn 调用次数不增加、返回卡带 `cached=True`；把缓存 date 改成 10 天前 → 重新搜（调用次数 +1）。
11. `format_card`：`source=="web"` 带 sources → 输出含「来源（联网检索」；`source=="lore"` → 不含。
12. `ui._brief_from_intent`（monkeypatch `researcher.research` 记录 kwargs）：intent scenario=meme → 调用的 kwargs 里 `force_web is True`；scenario=create → `force_web is False`。

全量：`unittest discover`（预期 122 之后 + 新增，唯一已知 error 仍 `test_style_lab_mock`）+ `py eval\agent_eval.py --mock --out-root %TEMP%\acc123\out --report-root %TEMP%\acc123\rep` → 3/3。

## 4. 约束

- **不真联网、不真调 API**（测试一律 patch/fake；别真的 `search_web` 打到 Bing）；不改 `agent_eval.py` / `agent_cases.json`；不改 `app.py`；不碰 `outputs/`、`runs/`、`data/last_refresh.txt`、`data/meme_db.json`、`data/meme_lore/lore.json`。
- 如果安装了新 Python 包 → 不行（只用标准库 + 现有 `requests`）。
- 不 commit / 不 push。完成后写 `trae_result.md`：改动文件、测试数（前→后）、eval 3/3、以及「失败回退链」一句话总结（cache → 本地 → 联网 → LLM 凭记忆 → {}）。
