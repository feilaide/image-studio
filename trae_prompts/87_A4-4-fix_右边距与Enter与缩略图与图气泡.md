# 87 — A4-4-fix：四个实测缺陷（右边留白 / Enter 失效 / 上传缩略图压花 / 成品图米色空盒）

> 上一版 86 号的逻辑全通（出图、记忆、还原、持久化都实测通过），但**视觉与输入**有 4 个我自己量出来的硬问题。这一轮只修这 4 个，不动任何业务逻辑。

---

## 我从 1280×900 实测里量到的事实（不是猜）

```
#agent_desk  left=38 right=38 top=26 bottom=26  width=1280  rectW=1280
   → 期望 width 1204（1280-76），实际 1280，右边缘跑到 1318，右边 38px 留白整块丢失
   → computed: box-sizing=border-box, padding=0, border=1px, min-width=0, max-width=none
   → 原因是 Gradio 全局 `.block{width:100%}` 把 width 算成 100%（=视口 1280），
     left/right 同时存在时 right 被忽略，于是从 38 往右铺 1280
```

```
#agent_chat_in textarea 里输入「你好」→ 按 Enter
   → textarea.value 仍是「你好」（没换行也没发出去）
   → #agent_chat_log 仍是空
   → 但点 #agent_send 按钮 → 1 秒内出现计划，链路正常
   → 结论：Gradio 的 chat_in.submit 没被 Enter 触发（lines=1 + max_lines=4 时它渲染成 textarea，
     Enter 被 Svelte 的 keydown 吃掉但不派发 submit）
```

```
#chat_file 上传后：w=38 h=38 overflow=hidden innerText=""
   → 但截图里 38×38 区域中，缩略图和一个 ✕ 按钮叠在一起、互相压花
   → 缩略图没有 object-fit:cover，toolbar 按钮 18×18 直接压在图上
```

```
成品图消息气泡：外层一个 735×350 的米色圆角盒（#fdfaf3 系），图只有 300×300 居中
   → 左右各空 ~215px，看起来像"图被关进一个大空盒"
```

---

## 要修的四项

### ① `#agent_desk` 右溢 38px

```css
#agent_desk{
  width:auto!important;      /* 关键：清掉 .block 的 width:100% */
  height:auto!important;
  left:38px!important; right:38px!important;   /* 让浏览器自己算宽度 */
  top:26px!important;  bottom:26px!important;
}
@media (max-width:900px){
  #agent_desk{left:0!important;right:0!important;top:0!important;bottom:0!important;
              border-radius:0!important;box-shadow:none!important}
}
```

**验收数字**：1280×900 下 `#agent_desk` 的 `rect.width === 1204`、`x===38`、`x+w===1242`、`y===26`、`y+h===874`；四边各 38/26/38/26。

---

### ② Enter 必须能发送

`chat_in.submit(_on_chat, ...)` 保留（别删），另外注入一段 JS 兜底：

```javascript
// app.py 的页面 JS（和现有 head 注入放一起）
(function(){
  function bind(){
    var ta = document.querySelector('#agent_chat_in textarea');
    if (!ta || ta.dataset.enterBound) return;
    ta.dataset.enterBound = '1';
    ta.addEventListener('keydown', function(e){
      if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return;  // Shift+Enter 换行，输入法组合不拦
      e.preventDefault();
      var btn = document.querySelector('#agent_send');
      if (btn) btn.click();
    });
  }
  document.addEventListener('DOMContentLoaded', bind);
  new MutationObserver(bind).observe(document.body, {childList:true, subtree:true});
})();
```

**要求**：
- 纯 Enter → 发送；**Shift+Enter → 换行**（不许两个都发）。
- 输入法组合中（`isComposing`）按 Enter 不发送，只确认候选词。
- 桌面 `#agent_send` 和 Enter 走同一个 `_on_chat`，不许复制一份逻辑。

**验收**：用脚本在 textarea 里 `type` 文字后 `press('Enter')`，2 秒内 `#agent_chat_log` 出现「我打算这么干」。

---

### ③ 上传后的 38×38 缩略图不许压花

目标：那 38×38 里**只有一张铺满的缩略图**；删除按钮小、半透明、悬停才明显。

```css
#chat_file img{width:100%!important;height:100%!important;object-fit:cover!important;border-radius:10px!important}
#chat_file .icon-button{width:14px!important;height:14px!important;min-width:14px!important;
  padding:0!important;background:rgba(255,255,255,.85)!important;border-radius:50%!important;opacity:.65}
#chat_file:hover .icon-button{opacity:1}
/* 文件名/大小这类文字一律不显示 */
#chat_file .file-name,#chat_file .file-size,#chat_file .upload-text{display:none!important}
```

（类名按你实际 DOM 调整，但**验收标准不变**：38×38 内主视觉是铺满的图，✕ 不遮住人脸主体。）

**验收**：上传 `assets/samples/style_sample_portrait.jpg` 后截 200×60 的局部图，肉眼确认没有「图标叠字」。

---

### ④ 成品图气泡收紧

```css
#agent_chat_log .message img,
#agent_chat_log img{max-height:340px!important;width:auto!important;max-width:100%!important;
  border-radius:10px!important;display:block}
/* 装图的那层容器跟着图走，别再铺满整行 + 米色底 */
#agent_chat_log .message:has(img),
#agent_chat_log [data-testid="bot"]:has(img){background:transparent!important;width:auto!important;
  max-width:360px!important;padding:0!important;border:none!important}
```

**验收**：出图后图片气泡外框宽度 ≤ 360px（不再是 735），米色底消失，图与消息左边缘对齐。

---

## 硬约束

- **不改**：`_on_chat` 的六个分支、`agent/director.py`、`agent/runtime.py`、`agent/critic.py`、记忆的读写时机。
- 不改 `agent_memory`、`_on_pick_memory`、`_on_new_chat`。
- 现有 769 条测试必须仍然全绿（唯一 error 仍是 `test_style_lab_mock` 缺 pytest）。

## 必须实测（贴数字，别写"符合预期"）

1. `#agent_desk` 的 `rect.width / left / right / top / bottom`（1280×900）。
2. Enter 发送：`type` 后 `press('Enter')` → 计划出现；再测 `Shift+Enter` → textarea 里出现换行且**没有**发出。
3. `#chat_file` 上传后局部截图（200×60）证明没压花。
4. 出图后图片气泡的外框宽度（期望 ≤360，之前 735）。
5. 606×695 复测：desk 仍全屏、`#agent_side` 仍 `display:none`、发消息正常。

## 交付

`trae_result.md`：4 项各写"改前实测值 → 改后实测值"，附 4 张截图路径（`%TEMP%\a45_shots\`）。