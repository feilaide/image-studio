# 125 — 创作助手视觉升级：Hero 建议卡 / 输入区 / 对话区 / 记忆栏（v82-2）

> v82-2：124 把 Agent 变成首页之后，**只做视觉精修**（不改任何行为、不改 id、不改文案）。
> 用户前一轮反馈：「agent 的进入 ui 太差了（审美一般），进入后的整体界面给我的感觉也一般」。
> 本任务把首页空态从「小胶囊 chips」升级为**三张建议卡**，并把输入区、对话区、左栏「创作记忆」、顶栏的细节统一到同一套冷蓝-白设计语言（主色 `#3E8CC9 → #43A8BE`，墨色 `#1f3a52`，线 `#eaf2f9`）。
> 依赖 124 已验收。**只动 `agent/ui.py`（`AGENT_CSS` + `build_agent_tab` 的 hero/hint 两处）与 `tests/`**；不 commit / 不 push；不真调 API。

---

## 0. 事实锚点

- `agent/ui.py::AGENT_CSS`（54–251）：`#agent_side`(60–112)、`#agent_empty`/`.ag-empty-*`/`#agent_chips`(116–139)、`#agent_chat_log` 气泡(141–177)、`#agent_actions`(179–189)、`#agent_composer`/`#chat_file`/`#agent_send`(191–250)。
- 空态结构（`build_agent_tab` 2644–2655）：`#agent_empty` 里一个 Markdown `<div class='ag-empty'><div class='ag-empty-icon'>✦</div><div class='ag-empty-t'>今天想创作点什么？</div><div class='ag-empty-s'>…</div></div>` + `gr.Row(elem_id="agent_chips")` 三个 `gr.Button`（**label 不能改**：`做一张水彩头像` / `来张梗图` / `把这张图调成电影感`，有测试断言）。
- 输入行：`#agent_composer`（`#chat_file` 回形针 + `#agent_chat_in` + `#agent_send`），其后紧跟 `chat_state = gr.State({})`（2680）。
- 测试锚点：`tests/test_agent_ui.py::test_a47_hero_and_send_button`（断言 `今天想创作点什么？`、`#agent_send::after{content:"↑"`、`width:min(660px, 92%)` 等仍在）、`test_chat_send_button_exists`（`chat_send` 值是 `➤`）、`test_side_col_exists`（`new_chat` 值 `＋ 新对话`）。**这些文案/值都不改**。

---

## 1. 空态 Hero（升级成三张建议卡）

1. `build_agent_tab` 里 `#agent_empty` 的 Markdown 改成（**保留原三行文字**，只加 class）：
   ```html
   <div class='ag-empty'>
     <div class='ag-empty-icon'>✦</div>
     <div class='ag-empty-t'>今天想创作点什么？</div>
     <div class='ag-empty-s'>我是你的创作助手 —— 说说你的想法，我来挑场景、调参数、把图做出来。</div>
   </div>
   ```
   保持不变即可（不强制改结构）；如果要加一个极小的眉标，只能加在 `.ag-empty-icon` 上方：`<div class='ag-empty-kicker'>创作助手</div>`（可选）。
2. CSS 升级（写在 `AGENT_CSS` 的 `.ag-empty-*` 一带，覆盖旧值）：
   - `.ag-empty-icon`：`width:64px;height:64px;border-radius:20px;font-size:28px;box-shadow:0 14px 32px rgba(62,140,201,.30), inset 0 1px 0 rgba(255,255,255,.35)`。
   - `.ag-empty-t`：`font-size:30px;font-weight:700;color:#17324d;letter-spacing:-.015em;margin-top:22px`。
   - `.ag-empty-s`：`font-size:14.5px;color:#6b86a0;margin-top:10px;line-height:1.6;max-width:440px;margin-left:auto;margin-right:auto`。
   - 空态整体上移一点点：`#agent_chat_col:has(#agent_empty) #agent_empty{padding-top:0!important;transform:translateY(-3vh)}`（1440×900 下整组视觉居中略偏上）。
   - 背景光晕：`#agent_empty::before{content:"";position:absolute;left:50%;top:-40px;width:520px;height:300px;transform:translateX(-50%);background:radial-gradient(closest-side,rgba(62,140,201,.10),rgba(62,140,201,0));pointer-events:none;z-index:-1}`（`#agent_empty` 空态是 `position:static` 时改用 `#agent_empty .ag-empty{position:relative}` 做定位锚点，别出横向滚动条）。
3. **三张建议卡**（`#agent_chips` 纯 CSS 改造，**按钮 label 一个字不改**）：
   ```css
   #agent_chips{display:grid!important;grid-template-columns:repeat(3,minmax(0,1fr))!important;gap:12px!important;
     width:min(600px,94%)!important;margin:26px auto 0!important;flex-wrap:nowrap!important}
   #agent_chips > button{display:flex!important;flex-direction:column!important;align-items:flex-start!important;
     justify-content:flex-start!important;gap:4px!important;white-space:normal!important;text-align:left!important;
     width:100%!important;min-height:104px!important;padding:14px 16px!important;border-radius:16px!important;
     background:#fff!important;border:1px solid #e3edf7!important;color:#1f3a52!important;
     font-size:14px!important;font-weight:600!important;line-height:1.4!important;
     box-shadow:0 2px 6px rgba(31,78,121,.05)!important;
     transition:transform .16s,box-shadow .16s,border-color .16s!important}
   #agent_chips > button:hover{transform:translateY(-2px)!important;border-color:#a9d0ec!important;
     box-shadow:0 12px 26px rgba(31,78,121,.12)!important;background:#fff!important;color:#1f3a52!important}
   #agent_chips > button::before{font-size:11.5px!important;font-weight:700!important;letter-spacing:.04em;
     color:#3E8CC9;margin-bottom:2px}
   #agent_chips > button::after{font-size:12px;font-weight:400;color:#7d95a9;line-height:1.5;margin-top:2px}
   #agent_chips > button:nth-child(1)::before{content:"✦ 风格头像"}
   #agent_chips > button:nth-child(1)::after{content:"水彩 · 工笔 · 油画，点一下直接出图"}
   #agent_chips > button:nth-child(2)::before{content:"😂 梗图"}
   #agent_chips > button:nth-child(2)::after{content:"发角色或梗，我查梗、想创意、配字幕"}
   #agent_chips > button:nth-child(3)::before{content:"🎞 调色 / 换画风"}
   #agent_chips > button:nth-child(3)::after{content:"先点 📎 传图，再说想要的感觉"}
   ```
   说明：按钮内只有 label 文本节点（居中前的 anonymous flex item 会被 `align-items:flex-start` 左对齐），`::before` 是上方小标、`::after` 是下方说明；若 Chromium 下 `::before` 排到文字下面，加 `order:-1` 到 `::before`、`order:2` 到 `::after`。
   ≥901px 三列；≤900px 改单列：`#agent_chips{grid-template-columns:1fr!important;width:min(420px,94%)!important}`。
4. 提示条（可选加分）：在 chips 下面加一行 `<div class='ag-empty-tip'>也可以点左侧「手动微调」一步步来 · 或者直接打字</div>` —— 只能作为 `#agent_empty` Markdown 里的一行静态 HTML（**不要新增组件**，别影响 `chat_empty` 的显隐逻辑）。

## 2. 输入区（composer）细节

1. `#agent_composer` 改成更「高」更柔和的一版：`border-radius:20px!important;border:1px solid #dfeaf6!important;padding:8px 10px 8px 12px!important;box-shadow:0 10px 30px rgba(31,78,121,.07),0 1px 2px rgba(31,78,121,.04)!important;align-items:center!important`（原来是 `align-items:flex-end`，多行时才需要底部对齐，用 `align-items:flex-end` 也行——保留原值即可）。
2. `:focus-within`：`border-color:#8cc0e6!important;box-shadow:0 0 0 4px rgba(62,140,201,.12),0 10px 30px rgba(31,78,121,.07)!important`。
3. 发送钮 `#agent_send`：36 → **38** 圆；`box-shadow:0 4px 12px rgba(62,140,201,.30)!important`；hover `filter:brightness(1.05);transform:translateY(-1px)`；`::after` 的 `↑` 字号 17。
4. 回形针 `#chat_file`：保持 36，圆角 12，hover 边框 `#a9d0ec`。
5. **新增一行输入提示**（功能向，小字）：在 `agent_chat_col` 里的 `gr.Row(elem_id="agent_composer")` 之后、`chat_state` 之前加：
   ```python
   gr.Markdown(
       "Enter 发送 · Shift+Enter 换行 · 📎 上传参考图（1–2 张最稳）",
       elem_id="agent_hint", elem_classes=["ag-hint"],
   )
   ```
   并把 `"agent_hint"` 加进 `build_agent_tab` 返回的 dict（键名新加，别改旧的）。
   CSS：`#agent_hint{flex:0 0 auto!important;text-align:center!important;margin:0 20px 12px!important;min-height:0!important} #agent_hint p{margin:0!important;font-size:12px!important;color:#9ab1c4!important;letter-spacing:.01em} #agent_chat_col:has(#agent_empty) #agent_hint{display:none!important}`（空态不显示，免得和 chips 抢视线）。
   **注意**：`agent/ui.py` 里 `_chat_outputs` 等列表是按位置解包的，新增组件**不要插进已有输出列表的位置**；加一个返回键 + 单独 CSS 即可。

## 3. 对话区（有消息时）

1. 消息行间距：`#agent_chat_log .message-row{padding:6px 26px!important;margin:10px 0!important}`；首条 `padding-top:18px`。
2. 用户气泡保持 `#e8f2fb`，再加 `font-size:15px;line-height:1.6`；`border-radius:16px 16px 4px 16px` 保留。
3. 助手消息底部与下一条的视觉分隔：`.message.bot + .message.bot` 的 `margin-top:2px`（Gradio 的 DOM 结构不一定连续，做不做都可，做的话用 `:has` 兜底别硬依赖）。
4. 图片消息：`#agent_chat_log img{border-radius:12px!important;box-shadow:0 6px 18px rgba(31,78,121,.12)!important}`（≤340px 的 max-height/max-width 规则保留）。
5. `#agent_actions` 按钮：主按钮 padding `9px 18px`；`:not(.primary)` 同尺寸；按钮组左对齐留白 `padding:0 26px 8px`（和消息行左缘对齐）。

## 4. 左栏「创作记忆」与顶栏

1. `#agent_side`：背景 `#f7fbfe!important`；`border-right:1px solid #e8f1f9!important`。
2. `#agent_new`：改成渐变实心（它现在是白底描边，在浅底上存在感弱）：`background:linear-gradient(135deg,#3E8CC9,#43A8BE)!important;color:#fff!important;border:none!important;box-shadow:0 6px 14px rgba(62,140,201,.26)!important;border-radius:12px!important;height:40px!important;font-size:13.5px!important`；hover `filter:brightness(1.04)`。
3. `.agent_side_title p`：`font-size:12px!important;font-weight:700!important;color:#5b7c96!important;letter-spacing:.06em!important;margin:14px 4px 2px!important`（标题文案 `创作记忆`/`创作记忆 · N` 由代码生成，不改）。
4. 空态提示 `.agent_side_hint p` 做成虚线卡：`border:1px dashed #cfe1f0;border-radius:12px;padding:12px 12px;background:#fff;color:#8ba4b8!important;font-size:12px!important`。
5. 顶栏 `#agent_desk_bar`（CSS 在 `app.py`，本任务允许改这 3 条）：底边 `border-bottom:1px solid #edf3f9!important`；`.ag-brand-mark` 28×28 圆角 9、`font-size:14px`；⚙ 按钮 hover 底 `#eef6fc`。

## 5. 测试

- 新增 `tests/test_agent_visual_v82.py`（纯源码断言，不启浏览器）：
  1. `agent/ui.py` 源含 `.ag-empty-t` 的 `font-size:30px`、`#agent_chips{display:grid!important;grid-template-columns:repeat(3`、`content:"✦ 风格头像"`、`content:"😂 梗图"`、`content:"🎞 调色 / 换画风"`。
  2. 三个 chip 的 label 仍是 `做一张水彩头像` / `来张梗图` / `把这张图调成电影感`（`build_agent_tab()` 取值断言）。
  3. `agent_hint` 在返回 dict 里，是 `gr.Markdown`，elem_id 为 `agent_hint`；文本含「Enter 发送」「Shift+Enter 换行」。
  4. `#agent_hint` 的 `:has(#agent_empty)` 隐藏规则存在。
- 旧测试（`test_a47_hero_and_send_button` 等）必须仍过——若改 CSS 时替换掉了 `width:min(660px, 92%)` 或 `#agent_send::after{content:"↑"` 这两个字符串，**同步更新那条断言**（改成新值），别删测试。
- 全量 `unittest discover` 通过（唯一已知 error 仍 `test_style_lab_mock`）。

## 6. 验收（截图自查，存 `%TEMP%\v82_125\`，不进仓库）

- 1440×900 空态：hero 居中略偏上；3 张建议卡同一行、等宽、有 hover 反馈（截图 1 张）；输入卡片居中 660；无整页滚动条、无横向溢出。
- 606×695：建议卡单列、hero 不溢出、输入卡片 92% 宽（截图 1 张）。
- 发一句话后（mock）：用户气泡浅蓝右对齐、助手文字行宽舒适；输入提示行出现、贴底（截图 1 张）。
- 有记忆时（可用 localStorage 或 mock 跑一张后）：左栏灰色虚线空态消失、缩略图 88×88 两列。
- 完成后 `trae_result.md`：改动文件、测试数、截图路径。
