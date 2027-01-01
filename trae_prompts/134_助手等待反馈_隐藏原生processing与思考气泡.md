# 134 — 助手等待反馈：藏掉 Gradio 原生 processing 浮层 + 自己的「正在想…」气泡

> 用户 2027-01-01 晚反馈（截图）：点了发送后，界面上出现两处难看的 `processing | 11.1s` 等宽小字 —— 一处叠在左栏「细节调试」的空态文字上，一处叠在输入框的占位字上；同时助手区还画了一整圈蓝色描边（Gradio 原生 pending 高亮框），而中间那屏「今天想创作点什么？」的空态大标题还留在原地、输入框里的字也没清、也没有任何“助手在思考”的反馈。
> 原因：Gradio 6 的原生 status tracker（`<div data-testid="status-tracker" class="wrap default full …">`：`.generating` = 2px 蓝色脉冲边框、`.meta-text` = `processing | 11.1s`）会给每个「pending 的输出组件」叠一层。`_on_chat` 的 outputs 里包含 `tune_box`（左栏）、`chat_in`（输入框）、`chatbot`（中间）→ 三处都被叠了原生浮层；真实模式对话模型要 10s 上下，所以特别显眼。
> 只改等待期间的视觉/交互反馈；**不改任何业务逻辑、不真调 API、不 commit / 不 push**；不碰 `outputs/`、`runs/`、`data/last_refresh.txt`、`data/meme_db.json`。

---

## 1. CSS：助手区不再显示原生 status tracker（`agent/ui.py` 的 `AGENT_CSS`）

1. 在 `AGENT_CSS` 里加（只限助手面板 `#agent_desk` 内，手动三 Tab 的 processing 不动）：
   ```css
   /* v84-134：助手区不用 Gradio 原生 processing 浮层（会叠在左栏/输入框上，还画一圈蓝框） */
   #agent_desk [data-testid="status-tracker"],
   #agent_desk .wrap.generating,
   #agent_desk .eta-bar{display:none!important}
   ```
2. 新增 busy 态样式（给下面 JS 用的 class，全部挂在 `#agent_desk` 上）：
   ```css
   /* 发送后 / 正在出图：hero 先藏（用户气泡已经在上面了，别同屏），发送键禁用感 + 转圈 */
   #agent_desk.ag-busy #agent_empty{display:none!important}
   #agent_desk.ag-busy #agent_send{pointer-events:none!important;opacity:.55!important}
   #agent_desk.ag-busy #agent_send svg,#agent_desk.ag-busy #agent_send:not(:has(svg)){
     animation:agSpin 1s linear infinite}
   #agent_desk.ag-busy #agent_send svg{animation:agSpin 1s linear infinite!important}
   @keyframes agSpin{to{transform:rotate(360deg)}}
   /* 「正在想…」气泡：默认不在；busy 时贴在对话区底部的小胶囊（不要盖住输入框） */
   #agent_desk .ag-thinking{display:none}
   #agent_desk.ag-busy .ag-thinking{display:inline-flex;align-items:center;gap:8px;
     margin:2px 0 6px 2px;padding:7px 14px;border-radius:14px;background:#eef5fb;
     color:#5c7d98;font-size:13px;line-height:1.4;width:fit-content;
     border:1px solid #dcebf7}
   #agent_desk .ag-thinking .dot{width:5px;height:5px;border-radius:50%;background:#79a6c8;
     animation:agBlink 1.2s infinite ease-in-out}
   #agent_desk .ag-thinking .dot:nth-child(2){animation-delay:.2s}
   #agent_desk .ag-thinking .dot:nth-child(3){animation-delay:.4s}
   @keyframes agBlink{0%,80%,100%{opacity:.25}40%{opacity:1}}
   ```
   （细节可按实际 DOM 微调：如果 `#agent_send` 里不是 svg 而是文字 `➤`，用文字版动画即可——只求「禁用感 + 有东西在动」。）

## 2. JS：`AGENT_BUSY_JS`（`app.py`，挨着 `CHAT_ENTER_JS` 放）

1. 新常量 `AGENT_BUSY_JS`（同 `CHAT_ENTER_JS` 的写法：IIFE + `window.__studioAgentBusy` 防重复注入），挂载：
   ```python
   gr.HTML('<div style="display:none"></div>', js_on_load=AGENT_BUSY_JS, elem_id="agent_busy_boot")
   ```
   放在 `#agent_js_boot`（`CHAT_ENTER_JS`，app.py ~2257）旁边。
2. 行为（全部**事件委托**在 `document` 上，抗 Gradio 重渲染）：
   - **进入 busy**：`document` 捕获阶段 click：
     - 点在 `#agent_send` 上，且 `#agent_chat_in textarea` 的 `value.trim()` 非空 → 进 busy；
     - 点在 `#agent_float_send` 上（悬浮小窗的「发过去 →」，它 `.then(send_fn)` 走同一条 `_on_chat`）→ 也进 busy；
     - 点在 `#chat_go` 上（「▶ 就按这个做」，出图那一步，可能要 20–90 秒）→ 也进 busy（文案可换「正在出图…」，或共用）。
     - 空输入点发送（`_on_chat` 直接返回）不进 busy。
   - **进 busy 做的事**：
     1. `#agent_desk` 加 class `ag-busy`；
     2. 立刻清空输入框（`ta.value=''` 并 `dispatchEvent(new Event('input',{bubbles:true}))`），别等服务器返回才清；
     3. 往 `#agent_chat_col` 里 `#agent_chat_log` 之后插入（若还没有）：
        ```html
        <div class="ag-thinking" role="status" aria-live="polite">
          <span class="dot"></span><span class="dot"></span><span class="dot"></span>
          <span class="ag-thinking-text">正在想…</span>
        </div>
        ```
        （文案默认「正在想…」；若因 `#chat_go` 进入则「正在出图…」；`.ag-thinking` 必须在 `#agent_chat_log` 外面、`#agent_chat_col` 里面，别插进 Chatbot 的 DOM——Gradio 更新 Chatbot 会把里面冲掉。）
   - **退出 busy**（满足任一即退，幂等）：
     1. `MutationObserver` 盯着 `#agent_chat_log`（`{childList:true, subtree:true}`）：进 busy 之后第一次观察到 chat log 的 DOM 变化 → 再等 ~250ms（等这一帧渲染完）→ `exitBusy()`；如果一次响应更新触发多次变化，用 debounce 合并；
     2. 兜底计时器：进 busy 起 240s 未结束 → 自动 `exitBusy()`；
     3. 点 `#agent_new`（新对话）也 `exitBusy()`。
     `exitBusy()`：去 `ag-busy` class；移除 `.ag-thinking`（或留着但 CSS 已隐藏，无所谓）。
   - **不要做的事**：不要改 `#agent_chat_in` 的 placeholder、不要 focus/blur 抢焦点、不要给 `#agent_desk` 之外（手动三 Tab / 资产库）加任何 class。
   - 注意和 `CHAT_ENTER_JS` 共存：Enter 键流程是「Enter → 模拟 click `#agent_send`」，捕获到这次 click 就进 busy；`isComposing` 组合输入不会触发 click，不用管。
3. 自检建议：本机真实模式点一次发送会很慢（会真调 API，**不要点**）；在演练模式把 `_on_chat` 临时拖慢不现实 → 用 e2e 里 `page.evaluate("window.__studioAgentBusy && window.__studioAgentBusy(true)")` 这类**只供测试的开关**（如果实现里留了；可不留），或直接 `page.evaluate` 给 `#agent_desk` 加 `ag-busy` class + 插入 `.ag-thinking` 节点来验证 CSS 效果；再用一次正常演练发送验证「发完后 `ag-busy` 自动消失、`.ag-thinking` 不可见、hero 不再回来」。

## 3. 测试

1. 新建 `tests/test_busy_ui_v85.py`（离线）：
   - `agent.ui.AGENT_CSS` 含 `status-tracker`、`ag-busy`、`.ag-thinking`、`#agent_empty`；
   - `app.AGENT_BUSY_JS` 存在且含 `ag-busy`、`#agent_send`、`#chat_go`、`agent_chat_col`、`MutationObserver`、`ag-thinking`；`app.py` 里有 `js_on_load=AGENT_BUSY_JS`；不含 `<script>`（沿用 `test_skin_v31.py` 的口径）；
   - `CHAT_ENTER_JS` 原样保留（含 `__studioChatEnter`）。
2. `e2e_smoke.py` 追加（放在「左栏细节调试」段附近）：
   - 首屏静息态：`#agent_desk` 不带 `ag-busy`；`#agent_desk [data-testid="status-tracker"]` 若存在于 DOM，其 computed `display` 为 `none`；
   - 人为加 busy：`page.evaluate` 给 `#agent_desk` 加 `ag-busy` 并插入 `.ag-thinking` → `#agent_empty` 不可见、`.ag-thinking` 可见且文本含「正在想」、`#agent_send` 的 computed `pointer-events` 为 `none`、无横向溢出 → 去掉 class / 移除节点复原，`#agent_empty` 回来；
   - 演练发送一次「做一张水彩头像」（带参考图上传，或直接输入→计划卡→chat_go，照现有 e2e 的既有套路复用即可）：发完回到静息态（`#agent_desk` 无 `ag-busy`、`.ag-thinking` 不可见）。
3. 全量 `unittest discover`（唯一已知 error `test_style_lab_mock`）+ `eval\agent_eval.py --mock` 3/3 + e2e 全 PASS（项数写进报告）。

## 4. 交付

`trae_result.md`：改动文件清单、CSS/JS 关键片段、测试数（前→后）+ 原文、e2e 逐项、三视口截图（`%TEMP%\v84_134\`：1440 静息首屏 / busy 态示意（人为加 class 的截图：`.ag-thinking` 可见 + hero 藏 + 发送键变淡）/ 606 无溢出）与走查打勾、已知遗留。
不 commit / 不 push；不碰 `outputs/`、`runs/`、`data/last_refresh.txt`、`data/meme_db.json`；不真调 API（真实模式下不要点发送）。
