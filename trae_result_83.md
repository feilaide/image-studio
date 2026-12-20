# A4-1-fix 交付结果：Enter 能发送、欢迎卡横排、卡片高度不再塌陷

status: success（3 处必修全部修复；"顺带"的面板初始高 2341 → 2181，未到 2050，原因与可选收口见 §5）

## changed_files

| 文件 | 类型 | 说明 |
|---|---|---|
| `agent/ui.py` | 修改 | `chat_in` 加 `elem_id="agent_chat_in"`；`AGENT_CSS` 加窄屏媒体查询（对话气泡区 200px） |
| `app.py` | 修改 | `CHAT_ENTER_JS` 注入（Enter→点发送）；欢迎卡 CSS 重写（横排/字号/宽度/高度塌陷）；欢迎卡文案改 `wtitle`/`wdesc` 两行 HTML |
| `tests/test_agent_ui.py` | 修改 | +2 |

## 1. Enter 不能发送 → 采用修法 3（JS 转发到「发送」按钮）

按任务书顺序实测：

| 修法 | 结果 |
|---|---|
| 1. 保留 `chat_in.submit` 绑定 + `_on_chat` 里 strip | **无效**：按 Enter 时浏览器里 `queue/join` 请求数 **0**，`submit` 事件根本没触发（实测 textarea 值仍在，Chatbot 无气泡） |
| 2. `submit_btn="发送"` 并去掉独立 `chat_send` | 不采用：与本轮验收里"`chat_send.click` 与 `chat_in.submit` 指向同一函数、outputs 都是 `[chatbot, chat_in]`"冲突，且会把"发送"按钮从按钮行挪走 |
| 3. `keydown` 监听 + 转发点击 | **采用** |

`app.py:1972` 的 `CHAT_ENTER_JS`（挂在 `gr.HTML(js_on_load=...)`，`app.py:2861`，与 A3 的 NAV_SYNC_JS 同一套做法）：

```js
document.addEventListener('keydown', function(e){
  if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return;
  if (!e.target.closest('#agent_chat_in')) return;
  e.preventDefault();                 // 不换行
  ...找到 #agent_chat_col 里文字为「发送」的按钮并 click()
}, true);
```

- 只认 `#agent_chat_in`（`agent/ui.py:893` 新加的 elem_id），不误伤其它 textarea；
- `Shift+Enter` 仍是换行，中文输入法组合中（`isComposing`）不拦；
- `chat_send.click` 与 `chat_in.submit` 两条绑定都保留，`_on_chat` 同一函数。

## 2. 欢迎卡窄屏像弹窗

- 三个按钮横排：`gr.Row(elem_classes=["wrow"])` + 每个按钮 `scale=1, min_width=0`，CSS `#agent_welcome .wrow button{font-size:14px;padding:6px 8px;min-width:0;flex:1 1 auto;white-space:nowrap}`（`app.py:1967`）；
- 卡片宽度自适应：`width:min(340px, calc(100vw - 32px))`（`app.py:1958`）；
- 标题 16px、说明 13px / 行高 1.5：文案拆成 `<div class='wtitle'>` + `<div class='wdesc'>`（`app.py:2864-2865`，CSS 在 `app.py:1964-1965`）；
- 606 实测：卡片 **340 × 128px**（≤130 ✅），三个按钮 `y` 全为 **560**（同一行 ✅），x 分别为 257 / 368 / 450。

## 3. `#agent_welcome` 盒子高度塌陷

```css
#agent_welcome{display:block!important;height:auto!important;min-height:0!important; ...}
#agent_welcome > div{height:auto!important;min-height:0!important}
#agent_welcome .gr-group{display:block!important;height:auto!important}
```

实测：修复前外层 `rect=340×34`、内容 240 溢出；修复后外层 **340×128**，`scrollHeight` **126**，不再溢出。
（注：Gradio 会渲染两份同 `id` 的节点，隐藏副本 `340×26`；本轮所有数字都取可见那份。）

## 4. 顺带：窄屏压缩对话区

`agent/ui.py:52-57`（写进 `AGENT_CSS`）：

```css
@media (max-width: 748px){
  #agent_chat_col > .block:nth-child(2){ height: 200px !important; min-height: 200px !important; }
  #agent_chat_col > .block:nth-child(2) .wrapper,
  #agent_chat_col > .block:nth-child(2) .bubble-wrap{ height: 200px !important; }
}
```

宽屏仍 360px（Chatbot 的 `height=360` 未改），窄屏 200px；未新增任何控件。

## 5. 面板初始高（606 宽）

| | 数值 |
|---|---|
| 改前 | 2341px |
| 改后 | **2181px**（-160，正是气泡区 360→200 的量） |
| 目标 | ≤2050px ❌ |

拆解：`对话列 433（标题 62 + 气泡 200 + 输入 83 + 按钮行 88）+ 表单列 1732 + 间距 16 = 2181`。
表单列 1732px 由右侧原有控件决定、本轮不改；对话列已无空隙可压（200px 是任务书指定的气泡高度）。要再降 131px 只能动这三处之一：隐藏对话区标题（-62）、气泡再压到 120px（-80，低于指定值）、窄屏把输入框压到 1 行（-40）——都超出本轮授权，故未做，等确认。

## 6. 测试（+2 → 全量 754）

1. `test_chat_enter_and_button_share_handler`：`build_agent_tab()` 建出的依赖里，`fn is ui._on_chat` 且 `outputs == [chatbot, chat_in]` 的正好 **2** 条（`chat_send.click` / `chat_in.submit`）；
2. `test_chat_strips_whitespace`：`ui._on_chat("  \n ", [], "", True)` → `([], "")`，不报错。

```text
py -3.13 -m py_compile agent/ui.py app.py                → 通过
py -3.13 -m unittest tests.test_agent_ui tests.test_agent_chat → Ran 66 tests, OK
py -3.13 -m unittest discover -s tests -p "test_*.py"    → Ran 754 tests, FAILED (errors=1)
```

全量 752 → 754；唯一 error 仍是 `test_style_lab_mock`。

> 踩坑记录：`tests/test_compact_v39.py` 断言 `CUSTOM_CSS` 里不得出现 `flex:110`（旧规则遗留），所以欢迎卡按钮用 `flex:1 1 auto`，不用 `flex:1 1 0`。

## 7. 浏览器实测（7865，headless Edge，606×695 + 1280×900）

| 项 | 实测 |
|---|---|
| 按 Enter | 输入「我想做一张梗图」→ 气泡 **2 条**（`.role`: 用户原话 + 「梗图场景可以挑一条热点当背景…」），输入框清空 |
| 点「发送」 | 输入「风格化怎么做」→ 气泡 **2 条**（用户原话 + 「你现在在风格化场景…」） |
| 欢迎卡高度 | **128px**（目标 ≤130 ✅） |
| 按钮是否同行 | 是：三个按钮 `y=560` 全部相同 ✅ |
| 对话回复含 `【MOCK】` | 否 ✅ |
| 606 面板初始高 | **2181px**（目标 2050 ❌，见 §5） |
| 1280 两栏 | `agent_row` 958px，左对话 **377**，右表单 **565**，**gap 16**，两列同 `y=80` 并排 ✅，右列无空白 |
