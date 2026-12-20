# A4-1-fix 三处必修：Enter 不能发送、欢迎卡排版、卡片高度塌陷

> 项目：Image Studio ｜ `D:\项目\image-studio`
> 豆包实测（1280 窗口 / 606 内容宽，真点真输）结论：
> 形态方向成立——浮动入口在、欢迎卡会弹、刷新不再弹、两栏在宽屏并排（474 + 710，gap 16）、点「发送」能正常对话。
> 但有三处必须修。

## 问题 1（功能缺陷）：按 Enter 不发送

实测：
- 输入「我想做一张梗图」→ 按 `Enter` → 输入框被清空，**Chatbot 里一条消息都没有**；
- 输入「风格化怎么做」→ 点「发送」按钮 → 正常出现两条气泡。

即 `chat_in.submit` 这条路没把内容传进 `_on_chat`（`lines=2` 的 textarea 里 Enter 默认被当成换行，事件拿到的值是空/带换行）。

**修法（按顺序尝试，取第一个可行的）**：
1. `chat_in.submit(_on_chat, inputs=[..., chat_in, ...], outputs=..., show_progress="hidden")` 保持绑定，但 `_on_chat` 里先做 `text = str(message or "").strip()`（已有）——若仍为空，说明事件值没到；
2. 给 `chat_in` 加 `submit_btn="发送"`（Gradio 6 支持把提交按钮绑到 textbox），并去掉独立的 `chat_send` 按钮，避免两套入口打架；
3. 若 2 不适用，用 `js` 监听：`chat_in` 加 `elem_id="agent_chat_in"`，在 `AGENT_CSS` 同级注入一段 JS，`keydown` 时若 `Enter` 且非 `Shift` → 阻止换行并 `click()` 发送按钮。

**验收**：两种方式都必须各测一次——按 Enter 出气泡、点发送出气泡。

## 问题 2（审美，用户最在意）：欢迎卡在窄屏像弹窗

实测 606 宽：卡片 340px 占屏 56%，3 个按钮竖排堆到 **122px 高**（每个 40px 却占满一行），整个卡片压在侧栏上，视觉笨重。

修：
1. 三个按钮改**横排**：`scale=1` + `min_width=0`，字号 14px，内边距 `6px 8px`（CSS 类 `#agent_welcome .wrow button`）；
2. 卡片宽度自适应：`width:min(340px, calc(100vw - 32px))`；
3. 标题字号降到 16px，说明文字 13px、行高 1.6；
4. 卡片整体目标高度 **≤ 130px**。

## 问题 3（结构）：`#agent_welcome` 盒子高度塌陷

实测：外层 rect 高 **33px**，内部内容 **240px** 溢出（靠 overflow 可见兜住，视觉才没崩）。
修：`#agent_welcome{display:block;height:auto}`，内部第一层 `> div{height:auto}`，并给 `#agent_welcome .gr-group{display:block}`。

## 顺带（不加控件）：窄屏压缩首屏占用

606 宽下 Agent 面板初始高 2317px（对话区 591 + 表单 1710）。
在 `AGENT_CSS` 里加媒体查询，**不加任何控件**：

```css
@media (max-width: 748px){
  #agent_chat_col .block:nth-child(2){ min-height: 200px; }
}
```

即窄屏对话气泡区默认 200px，宽屏仍是 360px。目标：606 宽下面板初始高 **≤ 2050px**。

## 测试（+2，`tests/test_agent_ui.py`）

1. `test_chat_enter_and_button_share_handler`：`chat_send.click` 与 `chat_in.submit` 指向同一个函数（`_on_chat`），且 `outputs` 都是 `[chatbot, chat_in]`；
2. `test_chat_strips_whitespace`：`_on_chat("  \n ", [], "", True)` → 返回 `([], "")` 且不报错（空消息直接忽略）。

## 验收

```powershell
py -3.13 -m py_compile agent/ui.py app.py
py -3.13 -m unittest tests.test_agent_ui tests.test_agent_chat
py -3.13 -m unittest discover -s tests -p "test_*.py"
```

全量 752 → 754。

## 浏览器实测（必须，附数字）

606×695：
1. 按 Enter → 出现两条气泡（截图）；
2. 点发送 → 也出现两条气泡；
3. 欢迎卡实测高度（目标 ≤130px）、3 个按钮是否同行（量各自 `y` 是否相同）；
4. Agent 面板初始高（目标 ≤2050px）。

1280 宽（把 `#agent_row` 临时设 1200 宽即可验证，或用真实宽窗）：
5. 两栏仍并排、右列不空、`gap` 仍 16。

## 交付

`trae_result.md`：Enter 最终用的哪种修法、欢迎卡高度与按钮同行判定、面板初始高、
两次发送（Enter / 按钮）的气泡条数、宽屏两栏数字。