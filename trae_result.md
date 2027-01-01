# 131 号交付：v83-3 手动页「悬浮助手小窗」+ 助手页新手引导收口

status: success（`✦ 创作助手` 悬浮球升级成小窗：输入一句 →「发过去 →」= 回助手并当作一次用户消息走完整条发送链（与手打完全同一条 `.then`，含打字确认）；「回到创作助手」直接回；`✕` 收起。助手 hero 空态加一行四段能力小字做新手引导；文案/文档统一到 v83 口径。全量 **1196 tests**（唯一已知 error `test_style_lab_mock`）、`eval --mock` 3/3、`e2e_smoke.py` **55/55 PASS**、走查 5 项全部 ✅）

## 1. 改动文件清单

| 文件 | 改动 |
|---|---|
| `app.py` | ① 悬浮球旁新增小窗 `#agent_float_panel`（标题行 + `✕`、输入行 + `发过去 →`、`回到创作助手`）+ `float_open = gr.State(False)`；② 绑定改写：`agent_float.click` 改为开/关小窗，新增 `float_close` / `float_home` / `float_send`（send 后 `.then(send_fn).then(confirm_fn)`，与 `chat_send` 同一条链）；③ `float_home` 与 `_float_to_agent` 复用 `_back_to_agent()`，保证 `selected="agent"` 永远与 `["show-agent"]` 一起出现；④ 小窗 CSS（`position:fixed` 右下 348×132、700px 媒体查询左右贴边；**没有**给面板写 `display!important`）；⑤ `_adv_bar()` 文案改「**手动微调 · 高级模式** —— 想省事就回创作助手，用说的（右下角 ✦ 也能问一句）」；⑥ 129 的「点它回助手」注释同步改；⑦ 小窗占位符收到一行放得下 |
| `agent/ui.py` | ① hero 空态加 `.ag-caps` 四段小字（说需求直接出图 / 组图·字幕 / 联网找梗 / 不满意 → 左栏「细节调试」点着改）+ `.ag-caps` CSS；② 返回 dict 新增 6 个键 `send_fn / send_inputs / send_outputs / confirm_fn / confirm_inputs / confirm_outputs`（47 → 53 键，直接复用现有 `_on_chat` / `_chat_inputs` / `_chat_outputs` / `_on_confirm` / `_confirm_inputs` / `_confirm_outputs`） |
| `agent/kb.py` | `tweak` 条答疑改口径：加「左栏「细节调试」里的 🎨 风格、🖼 原图」「手动页点右下角 ✦ 创作助手说一句」，全文 116 字（≤120 的既有上限） |
| `README.md` | 「形态」整段改 v83（独立页无侧栏 / 左栏细节调试 + 创作记忆 / 🛠 手动调试进二级页 / 右下角小窗 / hero 能力小字就是新手引导）；e2e 项数 23 → 55 |
| `docs/项目总控.md` | 最后更新 → 2027-01-01；1.1 新增 v83 记录；「形态」条改 v83 口径；e2e「v82 起 23 项；v83 起 55 项」 |
| `tests/test_float_panel_v83.py` | 新增 12 条：6 个新键存在 / `send_fn is ui._on_chat`、`confirm_fn is ui._on_confirm` / 输出长度 11·9·6 / mock 离线跑一遍与 `send_outputs` 等长 / 小窗 5 个 elem_id 与 4 处绑定源码 / 面板 CSS / `float_send.click` 后至少两次 `.then` / `.ag-caps` 四段 + CSS / 三张建议卡 label 未动 / `_adv_bar` 新文案 / kb 新口径 |
| `tests/test_agent_ui.py` | `test_build_tab` 键数 47 → 53（**目录扫描后实际为 1196 tests，符合预期**） |
| `tests/test_agent_portal_v83.py`、`tests/test_app_agent_wiring.py` | 129 断言里「点球直接回助手」的部分改成 131 形态（`float_home.click` / `agent_float.click`），语义不变 |
| `e2e_smoke.py` | 42 → 55 项：hero 四段能力小字 / 点球开窗 / 小窗不盖主输入区 / `✕` 收起 / 再开 / 回助手 / 风格渲染页经小窗回助手 / 资产库经小窗回助手 / 「发过去」空输入回助手且不乱发 / 606 开小窗不溢出 |

`outputs/`、`runs/`、`data/last_refresh.txt`、`data/meme_db.json` 未碰（mock 链路只在单测的 `tempfile` 里跑）；未 commit / 未 push；未真调 API。

## 2. 交互与实现要点

- **「发过去 →」不是新写的发送逻辑**：`float_send.click(_float_to_agent)` 先把话灌进 `#agent_chat_in` 并回门户态，再 `.then(send_fn, inputs=send_inputs, outputs=send_outputs).then(confirm_fn, …)` —— 与 `chat_send.click` 是同一对函数、同一批 inputs/outputs（130 给 `_chat_outputs` 加了 `tune_box`，这里自动带上）。
- **`selected="agent"` 仍严格配对 `["show-agent"]`**：`float_home` 与 `_float_to_agent` 都写成 `_back_to_agent() + (...)`，129 的逐行断言继续成立。
- **面板收起靠 Gradio 的 `visible`**：CSS 里只给 `#agent_float_panel` 写 `position/width/...`，只有 `body:has(#view_switcher.show-agent) #agent_float_panel{display:none!important}` 一条 display 规则（门户态专属），所以 `✕` / 空态回退都正常。
- 面板尺寸（1440×900 实测）：348×132，`right:22px`、`bottom:74px`（球在 `bottom:22px`，不重叠）；标题单行省略、`✕` 26×26、输入 239×34 + `发过去 →` 73×34、`回到创作助手` 318×28；606×695 实测左右 10px 贴边、`docOverflow=0`。

## 3. 全量回归（原文）

```
ERROR: test_style_lab_mock (unittest.loader._FailedTest.test_style_lab_mock)
ImportError: Failed to import test module: test_style_lab_mock
ModuleNotFoundError: No module named 'pytest'
Ran 1196 tests in 121.557s
FAILED (errors=1)
```

测试数 **1184 → 1196**（+12），唯一 error 仍是既有的「环境缺 pytest」。

`eval/agent_eval.py --mock --out-root %TEMP%\v83_131\out --report-root %TEMP%\v83_131\rep` → **总结果：3/3 通过**。

`e2e_smoke.py --url http://127.0.0.1:7876/ --shots %TEMP%\v83_131` → **SMOKE PASS (55/55 passed)**，本轮新增 13 项原文：

```
PASS hero 能力小字（四段）              PASS 小窗 → 侧栏又隐藏
PASS 能力小字含细节调试引导              PASS 小窗 → 球与小窗都隐藏
PASS 点球 → 悬浮小窗打开                PASS 风格渲染页点球 → 小窗打开
PASS 小窗不盖住主输入区                 PASS 小窗「发过去」→ 回助手且小窗收起
PASS 小窗「回到创作助手」→ 回助手        PASS 空输入不乱发消息
PASS 手动页点球 → 小窗打开              PASS 小窗 ✕ 收起
PASS 再点球 → 小窗又打开                PASS 606 手动页小窗可打开 / 606 小窗无横向溢出
```

## 4. 走查（5 项，全部 ✅）

- [x] **手动页右下角 ✦ → 小窗**：标题「✦ 创作助手 · 说一句我接手」单行、`✕` 在右、输入框 + `发过去 →` 同行、`回到创作助手` 整行；面板不压主输入区（`#agent_character_name` 等在左侧）；1440×900 与 606×695 均 `docOverflow=0`（截图 `01c_float_panel.png`、`07_narrow_float.png`）。
- [x] **「回到创作助手」** → 回首页 + 侧栏隐藏 + 小窗关闭（e2e「小窗「回到创作助手」→ 回助手」+「小窗 → 球与小窗都隐藏」）。
- [x] **首页空态**：hero 副标下一行四段能力小字，1440 一行放得下（截图 `01_portal.png`）；606 由 `.ag-caps` 的 `flex-wrap` 自然换行。
- [x] **演练模式小窗发一句**：链路本身在单测里验过（`tests/test_float_panel_v83.py::test_mock_chat_runs_offline`，`tempfile` + `patch("agent.ui.AgentRuntime")`，与 `send_outputs` 等长、末位是清单 HTML）；浏览器里只做了**空输入**点「发过去 →」（证明回助手 + 小窗收起 + 不误发消息），没在页面上真发一句话 —— 那会把 mock 成品写进 `outputs/_mock/` 与 `runs/`，与本轮「不碰这两个目录」的约束冲突。
- [x] **无 pageerror / 无断图**（e2e 全程计数 0）。

截图：`%TEMP%\v83_131\01_portal.png`（hero + 四段小字）、`01c_float_panel.png`（小窗）、`01b_tune_jump_style.png`、`02_manual_studio.png`、`03_library.png`、`07_narrow_float.png`（606 小窗）。

## 5. 已知遗留

1. 小窗「发过去 →」在**真实模式**下也会照发（= 花真钱），没有二次确认；如要拦，可在 `_float_to_agent` 里判 `mock_check` 并回一句提示（本轮按任务书未加）。
2. 小窗与左侧抽屉的参数互不影响：小窗发的话走完整链路（会重排计划），不会「只改当前表单」。
3. 606 宽下 Gradio 侧栏本身是浮层，开小窗时侧栏仍盖在页面上（点左上 `‹` 收起）；这是 Gradio 的原生窄屏行为，未在本轮改。
4. 记忆墙点击还原（`memory_list.select`）仍不刷新左栏「细节调试」（130 起就如此，缺 `chat_state` 输出）；要一致的话需要把 `_restore_from_record` 的 state 接一个 `tune_box` 输出。
