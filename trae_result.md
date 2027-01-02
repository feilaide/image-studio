# 138 号交付：助手接线 —— 说「帮我找几张 XX 的图存进元素角色库」→ 联网找图 → 候选图 → 点名入库

status: success（对话里说找图 → 真实模式真联网搜候选并贴图 + 话术；用户回「第 2 张，存为 塔菲」才写库（默认存为角色，说「存为元素」进元素库，多张自动编号 `_1/_2`）；演练模式永不出网。顺带**修掉 134 的一个真 bug**：busy 时在捕获阶段清输入框会让消息发不出去。全量 **1278 tests**（唯一已知 error 仍是环境缺 pytest）、`eval --mock` 3/3、`e2e_smoke.py` **86/86 PASS**）

## 1. 改动文件清单

| 文件 | 改动 |
|---|---|
| `agent/collect.py`（**新增**，200 行） | ① `parse_collect_request(text)`：动作词（找/搜/收集/搜集/下载/来几张/找几张/来点/找一些）**且**落库词（元素角色库/角色库/元素库/入库/放进去/存进/放到/放进）才命中 → `{query, name, kind}`；`query` 剥掉指令腔（帮我/收集一下/网络热门/热门/梗图/形象图/images/的/一些/几张/放到…库/图…）后压空白截 40 字；`name` 取「叫/名字是/存为/存成 X」否则 `query` 前 12 字；`kind`：说「存为角色/存成角色/主角」→ 角色，否则句中有「元素」→ 元素，其余角色；② `parse_collect_pick(text, total)`：先抠 `第 N 张`，没有具体张数才把「都要/全部/都存」当全选；名字优先「名字 叫/是 X」→「存为/存成 X」→「叫 X」（跳过「元素/角色/元素库…」这类保留词）；`kind` 从「存为元素/元素库」或「存为角色/角色库/主角」判，都没有给 `None`（沿用请求时的 kind）；越界回 `{"indices": [], "error": "只有 6 张候选，选 1–6"}`；③ `candidates_text(query, items)`：`我找到 N 张候选（…挑着用）：` + 每张一行 `第 i 张：标题（来源：purl）` + 尾行教点名格式；④ `save_picked(items, indices, name, kind, *, query="")` → `(已保存名字, 失败说明)`：角色**只存 1 张**（多选时写「角色定妆图只能一张，其余可选存为元素」）走 `meme.save_character`；元素多张自动编号 `_1/_2` 走 `elements.save_element(description="联网找图：<query>"[:60], source=purl or murl)`；单张异常进失败列表不抛；⑤ `collect_for(query, *, limit=6, work_dir=None)`：唯一联网点（`COLLECT_FN` 可注入），目录 `outputs/_webimg/<YYYYMMDD_HHMMSS>_<slug>/`，异常返回 `[]` |
| `agent/ui.py`（3290 → 3400 行） | ① `from agent import collect`；② 新增 `COLLECT_MOCK_REPLY` / `COLLECT_EMPTY_REPLY` 与 `_collect_reply` / `_collect_pick_reply` / `_collect_request_reply`；③ `_on_chat_core` 在「改第 N 张」之后、「接话改」之前插两个分支：**A 挂着候选时点名**（`state["collect"]` 有 items 且 `parse_collect_pick` 命中 → `save_picked` → ✅ 回执 / 越界回「只有 N 张候选」→ 清 `state["collect"]`）、**B 找图请求**（mock → 「演练模式不联网——切真实模式…也可以自己来：🛠 手动调试 → 🎭 元素角色库 → 🌐 联网找图。」；真实 → `collect.collect_for` → 0 张回「没搜到候选…」；有 → 消息 `content` 用 `[{"type":"text",...}, {"type":"image","path":...}, …]`，并写 `state["collect"] = {items, query, name, kind}`）。两个分支都返回**10 值**（`chat_empty visible=False`、不动表单），`_on_chat` 外层照旧追加 `tune_box` → 11 值 |
| `agent/chat.py` | ① 【产品真实能力】新增「联网找图（真实模式）」一条（能搜图、下载候选给用户挑，点名才入库，多张编号，附手动入口）；② 【做不到的事】改成「不能自动批量入库（必须点名确认）；不能下载视频；不能访问要登录/付费的图源；演练模式不出网」+「风格库/作品库只能手动保存」；③ 【超边界回答格式】的例子换成不再反事实的（「下载视频我做不到，也不能自动把网图批量写进库」），路径例改成「🎭 元素角色库 → 🌐 联网找图 里搜关键词，挑一张存进来」 |
| `agent/kb.py` | `online` 改成新口径（**91 字**）：「能联网搜图给候选（真实模式）：说「帮我找几张 XX 的图放到元素角色库」，你回「第 2 张，存为 XX」就入库，不会自动存。手动：🛠 手动调试 → 🎭 元素角色库 → 🌐 联网找图。」；`assets` 补半句「也能点 🌐 联网找图 自己搜」（100 → **115 字**，仍 ≤120） |
| `tests/test_collect_flow_v85.py`（**新增**） | **19 条全离线**（解析 3 + 点名 5 + 话术 1 + `save_picked` 4 + 对话层 6）：`parse_collect_request` 原句 → query 含「永雏塔菲」、kind=元素；「帮我找几张柯基的图存进角色库」→ 角色；`parse_collect_pick` 三条示例断言（`{"indices":[1],"name":"永雏塔菲","kind":None}` / `[0,2]`+元素+塔菲 / `再暖一点`→None）+ 越界 error + 全选；`candidates_text` 行格式；`save_picked` 角色单张 / 多选只留一张且有说明 / 元素 `_1/_2` 且 source 正确 / 坏图进失败列表；对话层：mock 回「演练模式」+「🌐 联网找图」、真实分支（注入假 `COLLECT_FN`）→ content 是 `[text, image, image]` 且两张真图存在、`state["collect"]["items"]` 2 条、点名后 `characters/塔菲.jpg` 存在且 `collect` 已清、「1、2 存为元素，名字 塔菲」→ `塔菲_1`/`塔菲_2` + source 有值、假搜索返回 `[]` → 「没搜到候选」、没有候选时「第 2 张」不被当入库 |
| `tests/test_boundary_v85.py` | 按新口径改断言（16 条）：不再断言「不能联网搜图」，改断言「联网找图 / 点名 / 🌐 联网找图」；kb 探针改「联网搜图给候选」；`setUp` → `setUpClass`（prompt 只拼一次，省 30s） |
| `e2e_smoke.py`（82 → **86 项**） | 新增 4 项：切「○ 演练模式」→ 在输入框发「帮我收集一下网络热门梗图永雏塔菲的一些形象图放到元素角色库里」→ 回「演练模式不联网」/ 回复里给手动入口 / **134 真发送后自动回到静息态**（无 `ag-busy`、无 `.ag-thinking`）/ 无横向溢出；发完切回「● 真实模式」。截图 `04b_collect_mock.png` |
| `app.py` | **修 bug（134 遗留）**：`AGENT_BUSY_JS` 里进 busy 时的「清空输入框」由同步改成 `setTimeout(clearInput, 60)`——捕获阶段的 click 监听先于 Gradio 的发送逻辑，当场清空会让服务器收到空串（消息发不出去，e2e 抓到的就是这个）。 |
| `README.md` / `docs/项目总控.md` | README 能力边界那条改成 138 口径（能联网找图给候选、点头名才入库、多张编号、不下视频/不碰付费图源）；总控 1.1 新增「v85 助手联网找图（138 号）」一条 |

未 commit / 未 push；未碰 `runs/`、`data/last_refresh.txt`、`data/meme_db.json`；单测全离线（假 `COLLECT_FN` + tmp 目录，`collect.WEBIMG_DIR` / `meme.CHAR_DIR` / `elements.ELEM_DIR`·`DB_PATH` 全 patch）；**没有真联网端到端验证**（留给验收时由用户点头再做）；e2e 只走演练模式。

## 2. 各模块函数签名

```python
# agent/collect.py
parse_collect_request(text: str) -> dict | None          # {"query","name","kind"}
parse_collect_pick(text: str, total: int) -> dict | None # {"indices","name","kind"[,"error"]}
candidates_text(query: str, items: list[dict]) -> str
save_picked(items, indices, name, kind, *, query="") -> tuple[list[str], list[str]]
collect_for(query: str, *, limit=6, work_dir=None) -> list[dict]
```

解析样例（真跑）：

```
parse_collect_request("帮我收集一下网络热门梗图永雏塔菲的一些形象图放到元素角色库里")
→ {'query': '永雏塔菲', 'name': '永雏塔菲', 'kind': '元素'}
parse_collect_request("帮我找几张柯基的图存进角色库")   → {'query': '柯基', 'name': '柯基', 'kind': '角色'}
parse_collect_pick("第2张，存为永雏塔菲", 6)          → {'indices': [1], 'name': '永雏塔菲', 'kind': None}
parse_collect_pick("1、3 都要，存为元素，名字 塔菲", 6) → {'indices': [0, 2], 'name': '塔菲', 'kind': '元素'}
parse_collect_pick("都要，存为元素", 3)               → {'indices': [0, 1, 2], 'name': '', 'kind': '元素'}
parse_collect_pick("第9张，存为 塔菲", 6)             → {'indices': [], 'error': '只有 6 张候选，选 1–6'}
parse_collect_pick("再暖一点", 6)                     → None
```

## 3. system prompt 增量全文

【产品真实能力】里新增：

```
- 联网找图（真实模式）：用户说「帮我找几张 XX 的图放到元素角色库」时，能联网搜图、下载候选并展示给用户挑；用户点名「第 N 张，存为 名字」后才存进元素角色库（默认存为角色=梗图主角定妆图，说存为元素就进元素库；多张自动编号 _1/_2）。手动入口：🛠 手动调试 → 🎭 元素角色库 → 🌐 联网找图。
```

【做不到的事】改成：

```
- 不能自动批量入库（必须用户点名确认）；不能下载视频；不能访问要登录/付费的图源；演练模式不出网。
- 不能把任何图片自动写进风格库 / 作品库（这两个只能手动保存）；元素 / 角色也只能手动导入或点名入库。
- 不能生成视频；不能帮用户去别的网站操作浏览器、注册、登录。
```

## 4. kb 条目全文（含字数）

| id | 字数 | 全文 |
|---|---|---|
| `online`（改） | **91** | 能联网搜图给候选（真实模式）：说「帮我找几张 XX 的图放到元素角色库」，你回「第 2 张，存为 XX」就入库，不会自动存。手动：🛠 手动调试 → 🎭 元素角色库 → 🌐 联网找图。 |
| `assets`（改） | **115** | 侧栏「资产」里有 🎨 风格库、🎭 元素角色库、🖼 作品库。加元素：点 🎭 元素角色库页上传导入；加角色：🛠 手动调试 → 创作工坊「没有合适的主角？上传定妆图保存为新角色」，做梗图时「主角」下拉可选；也能点 🌐 联网找图 自己搜。 |

全部 16 条最大字数 **116**（`tweak`），仍满足 `≤120` 的硬约束。

## 5. 全量回归（原文）

```
ERROR: test_style_lab_mock (unittest.loader._FailedTest.test_style_lab_mock)
ModuleNotFoundError: No module named 'pytest'
Ran 1278 tests in 217.147s
FAILED (errors=1)
```

测试数 **1258 → 1278**（新增 `tests/test_collect_flow_v85.py` 19 条 + `test_boundary_v85` 多 1 条）。唯一 error 仍是既有的「环境缺 pytest」。
`eval\agent_eval.py --mock` → **总结果：3/3 通过**。
`e2e_smoke.py --url http://127.0.0.1:7876/ --shots %TEMP%\v85_138\shots` → **SMOKE PASS (86/86 passed)**，新增 4 项：

```
PASS  138 演练模式找图 → 回「演练模式不联网」
PASS  138 回复里给手动入口
PASS  134 真发送后自动回到静息态
PASS  138 找图回复后无横向溢出
```

## 6. 走查

- [x] **演练模式不发请求**（`04b_collect_mock.png`）：用户气泡「帮我收集一下网络热门梗图永雏塔菲的一些形象图放到元素角色库里」在右上，助手回「演练模式不联网——切真实模式（顶栏 ○ 演练模式 点一下）我再帮你找；也可以自己来：🛠 手动调试 → 🎭 元素角色库 → 🌐 联网找图。」；输入框已清空、无 `processing` 浮层、无蓝框、发送键颜色复原。
- [x] **busy 生命周期真验**：这次是**真点击发送**（演练模式，不出网），e2e 断言「发完 `#agent_desk` 无 `ag-busy`、无 `.ag-thinking`」——134 的 MutationObserver 退出路径首次拿到真发送的证据。
- [x] **修复回归**：首轮 e2e 两项 FAIL 就是「消息没发出去」——定位为 134 的清空输入框时机问题，改成 `setTimeout(..., 60)` 后复跑 86/86。
- [x] **候选/点名链路**：真实分支因为「不做真联网验证」，在单测里用注入的假 `COLLECT_FN` 跑通「2 张候选 → 贴两张图 → 第 2 张存为角色 → `characters/塔菲.jpg`」「1、2 存为元素 → `塔菲_1`/`塔菲_2` + source」。
- [x] **不污染既有对话分支**：`第2张，存为 塔菲`（无候选时）仍走原来的改第 N 张/普通对话，不会被抢；`做一张水彩头像` 不会被识别成找图。

## 7. 已知遗留

1. **真联网端到端没做**（任务书明确留给验收）：真实模式下说那句原话会真的去 Bing 搜图、落候选到 `outputs/_webimg/` 并贴进对话。注意 136 号的真联网试跑发现「多词查询偶尔返回不相关的图」（Bing 侧排序/风控），所以话术里提示「图来自网络，可能有水印/版权图，挑着用」。
2. **候选图会落在 `outputs/_webimg/`**（与 137 手动面板同目录约定）：作品库只扫 `outputs/` 顶层，不会被当作品；验收后可直接删该目录。
3. **`kind` 默认值来自请求句**：说「放到元素角色库里」→ 元素；之后想改成角色要明确说「存为角色」。若请求句里没提「元素」，默认是角色（梗图主角定妆图）。
4. **`parse_collect_request` 会吞掉「帮我找几张图」但没提落库的句子**（`has_store` 不成立就返回 `None`）——这类交给原有对话分支，符合「默认不自动入库」。
5. 单测里曾有一次误走 `mock=False` 的普通对话分支（真调了一次对话模型）——已改成 `mock=True`，`tests/test_collect_flow_v85.py` 现在 0.7s 跑完、全程无网络。
6. `data/last_refresh.txt` / `data/meme_db.json` 会被 app 启动时的「每日一次热点静默抓取」自动改写（产品固有行为，非本轮改动、未提交）。
