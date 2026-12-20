# 102 — Agent 对话窗：从「铺满全屏的浮层」改成「正常窗口大小」（+ 放大/还原按钮）

> 用户的验收意见（原话）：「agent 的聊天框感觉有点大，占据了整个屏幕，留给用户操作的地方又很少，就显得很空，
> 你可以调成正常窗口大小」。
>
> 现状：`#agent_desk` 是 `left/right:36px; top/bottom:24px`，1440×900 下宽 1368、高 852，几乎铺满整屏，
> 工作台只剩四周一圈边看不着；`::before` 还压了一层 `rgba(23,52,80,.22)` 的遮罩。
> 目标：**默认是一个居中的正常窗口（约 980×720，四角圆润、有阴影）**，周围能看到工作台、能点遮罩关掉；
> 头部右侧加一个「⤢ / ⤡」按钮可切到「铺满」再切回；≤900px 的窄屏仍然全屏（保持现状）。

---

## 0. 事实锚点（先读再改）

- `app.py` 约 1986–2005 行：
  ```css
  #agent_desk{position:fixed!important;width:auto!important;height:auto!important;
    left:36px!important;right:36px!important;top:24px!important;bottom:24px!important;
    z-index:1500;display:flex!important;
    flex-direction:column!important;overflow:hidden;background:#fff!important;padding:0;
    border-radius:20px!important;
    box-shadow:0 28px 80px rgba(23,52,80,.30),0 0 0 1px rgba(226,236,246,.9)!important;
    animation:agIn .22s cubic-bezier(.2,.8,.2,1)}
  #agent_desk::before{content:"";position:fixed;inset:0;z-index:-1;
    background:rgba(23,52,80,.22)}
  @keyframes agIn{from{opacity:0;transform:translateY(8px) scale(.985)}
    to{opacity:1;transform:none}}
  @media (max-width:900px){
    #agent_desk{left:0!important;right:0!important;top:0!important;bottom:0!important;
      border-radius:0!important;box-shadow:none!important}
    #agent_desk::before{display:none}
    #agent_fab{width:calc(100vw - 24px)!important;bottom:12px!important}
  }
  ```
- `app.py` 2984–3001 行：`gr.Group(visible=False, elem_id="agent_desk")` → `gr.Row(elem_id="agent_desk_bar")` → 品牌 Markdown / `agent_params_toggle`（⚙，`elem_id="agent_params_toggle"`）/ `agent_close`（✕，`elem_id="agent_close"`）；再 `build_agent_tab(...)`。
- `app.py` 2062–2110 行 `CHAT_ENTER_JS`：Enter 转发送、`pointerdown` 点 `#agent_desk` 外框外 → 点 `#agent_close`、`MutationObserver` 出现即聚焦 `#agent_chat_in textarea`。**这些 JS 依赖 `getBoundingClientRect()`，窗口化后照样成立，不要改它们的逻辑。**
- `agent/ui.py` 里 `#agent_side{flex:0 0 232px}`（创作记忆栏）、`#agent_chat_in{width:min(660px,92%)}`、`#agent_desk #agent_params{position:absolute;right:0;top:0;bottom:0;width:380px}`（⚙ 参数抽屉，浮在窗口内右侧）。
- `e2e_smoke.py` 20 项：含「首次进站自动打开对话层」「首屏无横向溢出」「关闭后底部命令条可见且居中(520)」「无断图 / 无 pageerror」——**这 20 项必须继续全过**。
- `tests/test_app_agent_wiring.py`：断言源码里有 `elem_id="agent_desk"` / `#agent_desk`；有的测试会断言 `app.py` 里存在某段 CSS 字符串——改完跑全量看有没有误伤。

---

## 1. 把 `#agent_desk` 改成窗口态（CSS）

替换 1988–1999 的规则为（**保留** `!important` 风格，Gradio 全局 `.block{width:100%}` 的坑还在）：

```css
/* 102：默认是居中的正常窗口（约 980×720），不再铺满全屏 */
#agent_desk{position:fixed!important;
  left:50%!important;top:50%!important;right:auto!important;bottom:24px!important;
  width:min(980px,calc(100vw - 72px))!important;
  height:min(720px,calc(100vh - 72px))!important;
  transform:translate(-50%,-50%);
  z-index:1500;display:flex!important;
  flex-direction:column!important;overflow:hidden;background:#fff!important;padding:0;
  border-radius:20px!important;
  box-shadow:0 28px 80px rgba(23,52,80,.30),0 0 0 1px rgba(226,236,246,.9)!important;
  animation:agInWin .22s cubic-bezier(.2,.8,.2,1)}
#agent_desk::before{content:"";position:fixed;inset:0;z-index:-1;
  background:rgba(23,52,80,.20)}
@keyframes agInWin{from{opacity:0;transform:translate(-50%,-48%) scale(.985)}
  to{opacity:1;transform:translate(-50%,-50%)}}
/* 102：点头部「⤢」切到铺满（加在 #agent_desk 上的类），再点还原 */
#agent_desk.ag-max{left:36px!important;right:36px!important;top:24px!important;bottom:24px!important;
  width:auto!important;height:auto!important;transform:none!important;animation:none!important}
```

> 注意：上面 `#agent_desk` 里我误留了 `bottom:24px!important` 与 `bottom:auto` 混写——请**只写 `bottom:auto!important;`**（即 `left:50%!important;top:50%!important;right:auto!important;bottom:auto!important;`），否则窗口会被拉伸到距底 24px。一个属性只保留一条。
> `#agent_desk.ag-max`（1 id + 1 class）优先级高于 `#agent_desk`，能覆盖；`transform:none!important` 必须写，否则还带着 `translate(-50%,-50%)` 就偏了。

`@media (max-width:900px)` 保持不变（窄屏仍全屏；此时 `transform:none` 也要显式写上：`#agent_desk{left:0!important;right:0!important;top:0!important;bottom:0!important;width:auto!important;height:auto!important;transform:none!important;border-radius:0!important;box-shadow:none!important;animation:none!important}`）。

窗口内三栏要重新核一遍宽度（980 窗口）：
- 左 `#agent_side` 232 + 中 chat 区 ≈ 748 → `#agent_chat_in{width:min(660px,92%)}` 放得下；
- ⚙ 抽屉 `width:380px` 浮在窗口右侧（`position:absolute;right:0;top:0;bottom:0`），打开时盖住 chat 右侧 380px，可接受；若抽屉 > 560px 高的窗口里显得挤，可把抽屉宽改成 `min(380px, 72%)`，其余不动。

---

## 2. 头部加「⤢ / ⤡」放大/还原按钮

- `app.py` 2995 行附近，在 `agent_params_toggle` **之前**插入：
  ```python
  agent_zoom = gr.Button("⤢", scale=0, elem_classes=["agent_icon_btn"], elem_id="agent_zoom")
  ```
- 纯前端切换，**不接任何 Python 回调**（不要给 `agent_zoom.click(...)` 绑 handler，免得触发 Gradio 重渲染/队列）。在 `CHAT_ENTER_JS` 末尾加一段：
  ```js
  // 102：窗口 / 铺满 切换
  document.addEventListener('click', function(e){
    var z = e.target && e.target.closest ? e.target.closest('#agent_zoom') : null;
    if (!z) return;
    var desks = document.querySelectorAll('#agent_desk');
    var desk = desks.length ? desks[desks.length - 1] : null;
    if (!desk) return;
    var max = desk.classList.toggle('ag-max');
    z.textContent = max ? '⤡' : '⤢';
    z.title = max ? '还原窗口' : '铺满';
  }, true);
  ```
- 按钮初始 `title` 由 CSS/属性补：`#agent_zoom{...}` 可加 `content` 不行——就在 JS 里首次给 `z.title` 设默认（或者简单在 `gr.Button("⤢", ...)` 后无 title 也行，不强制）。
- 关闭再打开时 `ag-max` 是否保留？**不保留**（每次打开都是默认窗口态）：`MutationObserver` 里 `open && !window.__studioDeskOpen` 那一刻执行 `desk.classList.remove('ag-max')` 并把 `#agent_zoom` 文本还原 `⤢`。

---

## 3. 遮罩与交互保持

- `#agent_desk::before` 遮罩从 `.22` 调到 `.20` 或保留 `.22` 均可（保留也行）；点窗外关闭的 pointerdown 逻辑不改；
- 不新增拖拽、不做记忆位置（超范围，不做）。

---

## 4. 测试 / 验收

1. 全量单测：`$env:PYTHONPATH="."; py -m unittest discover -s tests -p "test_*.py"` → 除 `test_style_lab_mock` 外全绿；如某条老测试断言了旧的 `left:36px!important;right:36px!important` 等 CSS 原文 → 更新成新的窗口态断言并在报告说明。
2. `tests/test_app_agent_wiring.py` 增加：源码含 `min(980px,calc(100vw - 72px))`、`agInWin`、`#agent_desk.ag-max`、`elem_id="agent_zoom"`；`CHAT_ENTER_JS` 含 `ag-max` 切换。
3. 起本地服务（`7865` 端口或自选空闲端口，脚本照旧放 `%TEMP%`）跑 `py e2e_smoke.py --url http://127.0.0.1:7865/ --shots <dir>` → **20/20**。
4. 1440×900 视口截图（用 playwright 或 `e2e_smoke` 同款）：
   - 打开对话层后 `document.querySelector('#agent_desk').getBoundingClientRect()` → 宽 ≈980、高 ≈720，且在视口内居中（left≈230, top≈90）；四角外露出的工作台背景可见（截图确认）；
   - 点 `#agent_zoom` → rect 变成 ≈1368×852 铺满；再点 → 回到 ≈980×720；
   - 关闭后底部命令条正常；无 pageerror。
5. `trae_result.md`：改的行号、验收 1–4 的结果与截图路径。

---

## 5. 不要做的事

- 不改 `agent/ui.py` 的三栏内部结构（`#agent_side` 232、`#agent_chat_in` 660、`#agent_params` 380 保持）；
- 不改 `CHAT_ENTER_JS` 里已有的 Enter 发送 / 点外关闭 / 自动聚焦逻辑（只在末尾追加切换段 + 打开时清 `ag-max`）；
- 不给 `agent_zoom` 绑任何 Python 回调；
- 不改 `#agent_fab` 样式（除了窄屏 media 里那条已存在的）；
- 不 commit / 不 push。