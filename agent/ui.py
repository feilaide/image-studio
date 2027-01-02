"""创作 Agent 面板（纯 UI 模块）：表单 → Brief → 计划卡 / 状态文案。

边界：
- 不依赖 app.py，可在任意 gr.Blocks() 里构建；
- 不启动服务、不直接出网，出图全部经 AgentRuntime；
- AgentRuntime 含 threading.Lock，不能进 gr.State，只存 session_id 字符串。
"""

from __future__ import annotations

import html
import re
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import gradio as gr

from agent import hotspot as hotspot_mod
from agent import chat as chat_mod
from agent import collect
from agent import director, ideator, researcher, scout, series_director
from agent import moderation, policy
from agent.brief import BriefError, detect_aspect, parse_brief, validate_brief
from agent.contracts import Brief, Plan, Step
from agent.planner import PlannerError
from agent.runtime import AgentRuntime
from modules import style_lab


class AgentUIError(ValueError):
    """面板输入校验失败，消息为中文人话。"""


HARD_OPTIONS = {
    "不改脸": "no_face_change",
    "不加字": "no_text",
    "保持构图": "keep_composition",
    "不出现多手多脚": "no_extra_limbs",
}

STATUS_LABELS = {
    "done": "完成",
    "failed": "失败",
    "paused": "已暂停",
    "cancelled": "已取消",
    "running": "进行中",
}

PLAN_HINT = "先选场景传图，再点生成计划"

# 126 号/v82-4：真实 / 演练模式的顶栏文案与切换（mock_check 仍是唯一真相源）
MODE_PRACTICE = "○ 演练模式"
MODE_REAL = "● 真实模式"


def mode_label(mock_flag) -> str:
    """顶栏模式按钮文案：演练 / 真实。"""
    return MODE_PRACTICE if mock_flag else MODE_REAL


def default_mock() -> bool:
    """没有任何可用生图模型（env 缺 key）→ 默认演练；配了 key → 默认真实。"""
    try:
        from agent import policy as _policy

        return not any(
            getattr(_policy.MODELS[m], "kind", "") == "image"
            for m in _policy.available_models()
        )
    except Exception:
        return True


def toggle_mode(mock_flag):
    """点顶栏模式按钮：翻转 + 同步文案（给 app.py 的 click 回调）。"""
    new_mock = not bool(mock_flag)
    return gr.update(value=new_mock), gr.update(value=mode_label(new_mock))


# A4-1：Agent 两栏（左对话、右表单）。由 app.py 拼进 CUSTOM_CSS
# A4-2：对话为主（6:4）
# A4-3：创作助手视觉重构 —— 三段式（header 56 / 对话流 flex / 输入行 auto），表单改右侧抽屉
# v82：助手就是首页（内嵌在主区第一个 Tab 里，不再是浮层），并加了模式按钮 / 方案卡 / 语气分轨
# A4-4：左侧「创作记忆」栏（232px，窄屏隐藏）+ 上传框回形针 + 发送钮阴影收敛
AGENT_CSS = """
#agent_row{flex:1 1 auto!important;min-height:0!important;display:flex!important;gap:0!important;
  padding:0!important;flex-wrap:nowrap!important}
#agent_row > div{min-width:0}
/* A4-4：左侧「创作记忆」栏：固定 232px，只在出图后写一条 */
/* A4-7：左侧栏底改浅面，边距收紧；栏底一行浅色说明（伪元素，不新增组件） */
#agent_side{flex:0 0 232px!important;width:232px!important;min-width:232px!important;
  max-width:232px!important;height:100%!important;background:#f6fafd!important;
  border-right:1px solid #eaf2f9!important;padding:14px 12px 12px!important;
  display:flex!important;flex-direction:column!important;flex-wrap:nowrap!important;
  gap:10px!important;overflow:hidden!important}
#agent_side::after{content:"成品保存在 outputs/";margin-top:auto;padding:6px 4px 0;
  font-size:11px;color:#a8bccd}
/* A4-7：＋ 新对话改成白底描边按钮，不再是渐变实心块 */
#agent_new{width:100%!important;height:38px!important;min-height:38px!important;
  border-radius:10px!important;background:#fff!important;color:#2f6f9e!important;
  border:1px solid #d7e7f5!important;font-size:13px!important;font-weight:600!important;
  padding:0!important;box-shadow:0 1px 2px rgba(31,78,121,.05)!important}
#agent_new:hover{background:#edf6fd!important;border-color:#b6d5ee!important}
.agent_side_title p{margin:10px 0 0!important;font-size:11px!important;font-weight:600!important;
  color:#8ba4b8!important;letter-spacing:.08em}
.agent_side_hint p{margin:0!important;font-size:12px!important;color:#a3b6c7!important;
  line-height:1.5}
/* A4-5：记忆改成 88×88 两列缩略图墙（Gallery），栏内滚动、不撑高整层 */
/* 图墙最高 3 行（272 = 88*3 + 4*2）：超 6 条栏内滚动，不撑高整层 */
#agent_memory{background:transparent!important;border:none!important;box-shadow:none!important;
  padding:0!important;display:flex!important;flex-direction:column!important;
  flex-wrap:nowrap!important;gap:0!important;overflow:hidden!important;
  flex:0 0 auto!important;min-height:0!important;width:180px!important;
  max-width:180px!important;height:auto!important;max-height:272px!important}
/* 180px = 88*2 + 4：让 Gradio 自带的两列布局正好落成 88 宽、4px 缝 */
#agent_memory .grid-wrap{flex:0 0 auto!important;min-height:0!important;
  overflow-y:auto!important;padding:0!important;width:180px!important;
  max-height:272px!important;
  scrollbar-width:thin;scrollbar-color:#d6e6f4 transparent}
#agent_memory .grid-wrap::-webkit-scrollbar{width:6px}
#agent_memory .grid-wrap::-webkit-scrollbar-thumb{background:#d6e6f4;border-radius:3px}
/* Gradio 自带的 masonry 用 --grid-cols 推列宽（实测 100+8 缝），这里钉成 88 + 4 缝 */
/* A4-7：图墙整体在 232 栏里居中，卡片圆角 10 → 12 */
#agent_memory .grid-container{grid-template-columns:repeat(2,88px)!important;
  grid-auto-rows:88px!important;grid-template-rows:repeat(3,88px)!important;
  gap:4px!important;justify-content:center!important;width:180px!important}
#agent_memory .gallery-item{width:88px!important;height:88px!important;margin:0!important}
#agent_memory .thumbnail-item{width:88px!important;height:88px!important;min-width:0!important;
  border-radius:12px!important;overflow:hidden!important;border:1px solid #e6eff8!important;
  background:#fff!important;box-shadow:0 1px 2px rgba(31,78,121,.06)!important;
  transition:transform .12s,box-shadow .12s;padding:0!important;margin:0!important}
#agent_memory .thumbnail-item:hover{transform:translateY(-1px);
  box-shadow:0 6px 16px rgba(31,78,121,.18)!important;border-color:#cfe3f4!important}
#agent_memory .thumbnail-item img{object-fit:cover!important;width:100%!important;
  height:100%!important;border-radius:11px!important}
/* 缩略图上的 caption 叠字 + 空态的上传块都不该出现 */
#agent_memory .caption-label,#agent_memory .caption-container,#agent_memory figcaption
  {display:none!important}
#agent_memory .upload-wrapper{display:none!important}
#agent_memory .thumbnail-item.selected,#agent_memory .thumbnail-item:focus-visible{
  border-color:#3E8CC9!important;box-shadow:0 0 0 2px rgba(62,140,201,.18)!important}
#agent_memory .icon-button-wrapper{display:none!important}
@media (max-width:900px){#agent_side{display:none!important}}
#agent_chat_col{flex:1 1 auto!important;min-width:0!important;height:100%!important;display:flex!important;
  flex-direction:column!important;flex-wrap:nowrap!important;background:transparent!important;
  border:none!important;box-shadow:none!important;padding:0!important;position:relative!important}
/* A4-7：空白页 = 问候 + 建议 + 居中输入卡片，整组在对话列里垂直居中（像新对话页） */
#agent_empty{position:absolute!important;left:0!important;right:0!important;top:0!important;
  padding:56px 24px 8px!important;text-align:center;z-index:5;pointer-events:none!important;
  background:transparent!important;border:none!important;box-shadow:none!important}
#agent_chat_col:has(#agent_empty){justify-content:center!important}
#agent_chat_col:has(#agent_empty) #agent_chat_log{display:none!important}
#agent_chat_col:has(#agent_empty) #agent_actions{display:none!important}
#agent_chat_col:has(#agent_empty) #agent_empty{flex:0 0 auto!important;width:100%!important;
  position:static!important;padding:0 24px!important;text-align:center}
.ag-empty-icon{width:56px;height:56px;border-radius:18px;margin:0 auto;
  display:flex;align-items:center;justify-content:center;
  background:linear-gradient(135deg,#3E8CC9,#43A8BE);color:#fff;font-size:26px;
  box-shadow:0 12px 28px rgba(62,140,201,.28)}
.ag-empty-t{font-size:26px;font-weight:600;color:#1f3a52;letter-spacing:-.01em;margin-top:18px}
.ag-empty-s{font-size:14px;color:#6d8598;margin-top:8px}
#agent_chips{justify-content:center!important;gap:10px!important;margin-top:20px!important;
  flex-wrap:wrap!important;pointer-events:auto!important}
#agent_chips > button{flex:0 0 auto!important;width:auto!important;min-width:0!important;
  max-width:none!important;background:#f4f9fd!important;border:1px solid #e2eef8!important;
  color:#35709c!important;border-radius:999px!important;font-size:13px!important;
  padding:8px 15px!important;box-shadow:none!important;white-space:nowrap!important;
  transition:background .15s,border-color .15s}
#agent_chips > button:hover{background:#e8f3fc!important;border-color:#b9d7ee!important;
  color:#2f6f9e!important}
/* 对话流：flex 撑满，滚动交给 bubble-wrap */
#agent_chat_log{flex:1 1 auto!important;min-height:0!important;display:flex!important;
  flex-direction:column!important;background:transparent!important;border:none!important;
  box-shadow:none!important;padding:0!important;overflow:hidden!important}
#agent_chat_log .wrapper{height:100%!important;min-height:0!important;display:flex!important;
  flex-direction:column!important}
#agent_chat_log .bubble-wrap{height:100%!important;overflow-y:auto!important;padding:8px 0!important}
#agent_chat_log .message-row{padding:6px 28px!important;gap:14px!important;margin:8px 0!important;
  background:transparent!important;border:none!important;box-shadow:none!important}
#agent_chat_log .message.user{background:#e8f2fb!important;color:#1f3a52!important;
  border:none!important;border-radius:16px 16px 4px 16px!important;padding:10px 14px!important;
  box-shadow:none!important;max-width:100%!important}
#agent_chat_log .message.bot{background:transparent!important;color:#24384a!important;
  border:none!important;border-radius:0!important;padding:6px 0!important;
  box-shadow:none!important;max-width:100%!important;line-height:1.75!important}
/* A4-4-fix：成品图不再被关进 735 宽的米色空盒 —— 容器跟图走，外层 ≤360 */
#agent_chat_log .image-container{width:auto!important;max-width:360px!important;
  height:auto!important;background:transparent!important;border:none!important;
  box-shadow:none!important;padding:0!important;margin:0!important}
#agent_chat_log .image-container > button{width:auto!important;max-width:360px!important;
  height:auto!important;padding:0!important;background:transparent!important;
  border:none!important;box-shadow:none!important;display:inline-block!important}
#agent_chat_log .image-frame{width:auto!important;height:auto!important;
  max-width:340px!important;background:transparent!important;border:none!important;
  padding:0!important;display:inline-block!important}
#agent_chat_log img{max-height:340px!important;max-width:340px!important;
  width:auto!important;height:auto!important;object-fit:contain!important;
  border-radius:10px!important;display:block!important}
#agent_chat_log .message:has(img){background:transparent!important;width:auto!important;
  max-width:360px!important;padding:0!important;border:none!important;box-shadow:none!important}
#agent_chat_log [data-testid="bot"]:has(img){background:transparent!important;
  width:auto!important;max-width:360px!important;padding:0!important}
#agent_chat_log .message .md,#agent_chat_log .message .prose{font-size:15px!important;
  line-height:1.75!important}
/* 复制/重试按钮：平时隐身，悬停才淡出来；Chatbot 右上角工具条整条隐藏 */
#agent_chat_log .message-buttons{opacity:0!important;transition:opacity .15s}
#agent_chat_log .message-row:hover .message-buttons{opacity:.55!important}
#agent_chat_log .top-panel{display:none!important}
/* 执行 / 微调两个按钮：主按钮渐变胶囊，次按钮白底蓝边胶囊 */
#agent_actions{flex:0 0 auto!important;gap:10px!important;padding:0 20px 8px!important;
  margin:0!important;flex-wrap:nowrap!important}
#agent_actions button{flex:0 0 auto!important;font-size:13px!important;padding:8px 16px!important;
  border-radius:999px!important;min-width:0!important;width:auto!important}
#agent_actions button.primary{background:linear-gradient(135deg,#3E8CC9,#43A8BE)!important;
  color:#fff!important;border:none!important;
  box-shadow:0 4px 12px rgba(62,140,201,.20)!important}
#agent_actions button:not(.primary){background:#fff!important;color:#2f6f9e!important;
  border:1px solid #d7e7f5!important;box-shadow:0 1px 2px rgba(31,78,121,.05)!important}
#agent_actions button:not(.primary):hover{background:#edf6fd!important;
  border-color:#b6d5ee!important}
/* A4-7：输入卡片 —— 对话态贴底，空白态 660 居中（见上面的 :has 规则） */
#agent_composer{flex:0 0 auto!important;display:flex!important;align-items:flex-end!important;
  gap:8px!important;flex-wrap:nowrap!important;padding:6px 8px!important;background:#fff!important;
  border:1px solid #dbe9f5!important;border-radius:16px!important;
  width:auto!important;max-width:none!important;margin:6px 20px 16px!important;
  box-shadow:0 6px 20px rgba(31,78,121,.06)!important;
  transition:border-color .15s, box-shadow .15s}
#agent_composer:focus-within{border-color:#7fb9e3!important;
  box-shadow:0 0 0 3px rgba(62,140,201,.12),0 6px 20px rgba(31,78,121,.06)!important}
#agent_chat_col:has(#agent_empty) #agent_composer{
  width:min(660px, 92%)!important;margin:22px auto 0!important;padding:6px 8px!important}
#chat_file{flex:0 0 36px!important;width:36px!important;min-width:36px!important;
  max-width:36px!important;height:36px!important;min-height:36px!important;
  max-height:36px!important;border-radius:10px!important;
  background:#f2f8fd!important;border:1px solid #e2ecf6!important;overflow:hidden!important;
  position:relative!important}
/* A4-4：Gradio 的 upload 文案被裁掉只剩空白方块，叠一个回形针图标顶上 */
#chat_file::after{content:"📎";position:absolute;inset:0;display:flex;align-items:center;
  justify-content:center;font-size:15px;line-height:1;color:#5b8db8;pointer-events:none;
  z-index:2}
#chat_file:has(img)::after{display:none}
#chat_file .image-container{width:100%!important;height:36px!important;padding:0!important}
#chat_file .image-frame{width:100%!important;height:100%!important;padding:0!important;
  border:none!important;background:transparent!important}
#chat_file .image-container,#chat_file .upload-container{background:#f2f8fd!important;
  border-color:#d7e6f3!important;border-radius:9px!important}
#chat_file .upload-container{width:34px!important;height:34px!important}
/* A4-4-fix：38px 里只放一张铺满的图；✕ 缩到 14px 半透明贴右上，全屏按钮直接藏掉 */
#chat_file img{width:100%!important;height:100%!important;object-fit:cover!important;
  border-radius:9px!important;display:block!important}
#chat_file .icon-button[aria-label="Fullscreen"]{display:none!important}
#chat_file .icon-button[aria-label="Remove Image"]{width:14px!important;height:14px!important;
  min-width:14px!important;min-height:14px!important;max-width:14px!important;
  max-height:14px!important;padding:0!important;border-radius:50%!important;
  background:rgba(255,255,255,.85)!important;border:none!important;box-shadow:none!important;
  position:absolute!important;top:2px!important;right:2px!important;z-index:3!important;
  display:flex!important;align-items:center!important;justify-content:center!important;
  opacity:.65}
#chat_file .icon-button[aria-label="Remove Image"] svg{width:8px!important;height:8px!important}
#chat_file:hover .icon-button[aria-label="Remove Image"]{opacity:1}
#chat_file .file-name,#chat_file .file-size,#chat_file .upload-text{display:none!important}
#chat_file svg{width:16px!important;height:16px!important}
#agent_chat_in{flex:1 1 auto!important;min-width:0!important;max-width:none!important;
  width:auto!important;border:none!important;box-shadow:none!important;
  background:transparent!important}
#agent_chat_in textarea{font-size:15px!important;line-height:1.6!important;color:#1f3a52!important;
  padding:9px 4px!important;border:none!important;background:transparent!important;
  box-shadow:none!important;resize:none!important}
#agent_chat_in textarea::placeholder{color:#a3b6c7}
#agent_chat_in .wrap,#agent_chat_in label{border:none!important;box-shadow:none!important;
  background:transparent!important}
/* A4-7：发送钮 36 圆 + 上箭头（用 ::after，不再用 ➤ 字符） */
#agent_send{flex:0 0 36px!important;width:36px!important;min-width:36px!important;
  max-width:36px!important;height:36px!important;min-height:36px!important;
  max-height:36px!important;padding:0!important;border-radius:50%!important;
  font-size:0!important;color:#fff!important;
  background:linear-gradient(135deg,#3E8CC9,#43A8BE)!important;
  box-shadow:0 2px 6px rgba(62,140,201,.18)!important}
#agent_send::after{content:"↑";font-size:16px;font-weight:700;color:#fff;line-height:1}
#agent_send:hover{box-shadow:0 4px 12px rgba(62,140,201,.26)!important}
#agent_send:disabled{opacity:.4;box-shadow:none!important}
/* ===== v82-2（125 号）：创作助手视觉升级（冷蓝-白一套） ===== */
/* 左栏「创作记忆」 */
#agent_side{background:#f7fbfe!important;border-right:1px solid #e8f1f9!important}
#agent_new{height:40px!important;min-height:40px!important;border-radius:12px!important;
  font-size:13.5px!important;background:linear-gradient(135deg,#3E8CC9,#43A8BE)!important;
  color:#fff!important;border:none!important;
  box-shadow:0 6px 14px rgba(62,140,201,.26)!important}
#agent_new:hover{filter:brightness(1.04);background:linear-gradient(135deg,#3E8CC9,#43A8BE)!important}
.agent_side_title p{margin:14px 4px 2px!important;font-size:12px!important;font-weight:700!important;
  color:#5b7c96!important;letter-spacing:.06em!important}
.agent_side_hint p{margin:0!important;border:1px dashed #cfe1f0;border-radius:12px;
  padding:12px!important;background:#fff;color:#8ba4b8!important;font-size:12px!important;
  line-height:1.5}
/* Hero：图标 / 标题 / 说明 / 光晕 */
.ag-empty-icon{width:64px;height:64px;border-radius:20px;font-size:28px;
  box-shadow:0 14px 32px rgba(62,140,201,.30),inset 0 1px 0 rgba(255,255,255,.35)}
.ag-empty-t{font-size:30px;font-weight:700;color:#17324d;letter-spacing:-.015em;margin-top:22px}
.ag-empty-s{font-size:14.5px;color:#6b86a0;margin-top:10px;line-height:1.6;
  max-width:440px;margin-left:auto;margin-right:auto}
#agent_chat_col:has(#agent_empty) #agent_empty{padding-top:0!important;transform:translateY(-3vh)}
/* v83-3（131 号）：hero 下方一行能力引导小字（606 宽自然换行） */
.ag-caps{display:flex;justify-content:center;gap:14px;flex-wrap:wrap;font-size:12.5px;
  color:#7d95a9;margin-top:8px}
.ag-caps span{white-space:nowrap}
#agent_empty .ag-empty{position:relative}
#agent_empty .ag-empty::before{content:"";position:absolute;left:50%;top:-40px;
  width:520px;height:300px;transform:translateX(-50%);pointer-events:none;z-index:-1;
  background:radial-gradient(closest-side,rgba(62,140,201,.10),rgba(62,140,201,0))}
/* 三张建议卡（label 文案不动，::before 小标 / ::after 说明由 CSS 提供） */
#agent_chips{display:grid!important;grid-template-columns:repeat(3,minmax(0,1fr))!important;
  gap:12px!important;width:min(600px,94%)!important;margin:26px auto 0!important;
  flex-wrap:nowrap!important;justify-content:stretch!important}
#agent_chips > button{display:flex!important;flex-direction:column!important;
  align-items:flex-start!important;justify-content:flex-start!important;gap:4px!important;
  width:100%!important;min-width:0!important;max-width:none!important;min-height:104px!important;
  white-space:normal!important;text-align:left!important;padding:14px 16px!important;
  border-radius:16px!important;background:#fff!important;border:1px solid #e3edf7!important;
  color:#1f3a52!important;font-size:14px!important;font-weight:600!important;
  line-height:1.4!important;box-shadow:0 2px 6px rgba(31,78,121,.05)!important;
  transition:transform .16s,box-shadow .16s,border-color .16s}
#agent_chips > button:hover{transform:translateY(-2px)!important;border-color:#a9d0ec!important;
  background:#fff!important;color:#1f3a52!important;
  box-shadow:0 12px 26px rgba(31,78,121,.12)!important}
#agent_chips > button::before{order:-1;font-size:11.5px!important;font-weight:700!important;
  letter-spacing:.04em;color:#3E8CC9;margin-bottom:2px}
#agent_chips > button::after{order:2;font-size:12px;font-weight:400;color:#7d95a9;
  line-height:1.5;margin-top:2px}
#agent_chips > button:nth-child(1)::before{content:"✦ 风格头像"}
#agent_chips > button:nth-child(1)::after{content:"水彩 · 工笔 · 油画，点一下直接出图"}
#agent_chips > button:nth-child(2)::before{content:"😂 梗图"}
#agent_chips > button:nth-child(2)::after{content:"发角色或梗，我查梗、想创意、配字幕"}
#agent_chips > button:nth-child(3)::before{content:"🎞 调色 / 换画风"}
#agent_chips > button:nth-child(3)::after{content:"先点 📎 传图，再说想要的感觉"}
@media (max-width:900px){
  #agent_chips{grid-template-columns:1fr!important;width:min(420px,94%)!important}
  #agent_chips > button{min-height:0!important;padding:12px 14px!important}
}
/* 输入区提示行（空态隐藏） */
#agent_hint{flex:0 0 auto!important;text-align:center!important;margin:0 20px 12px!important;
  min-height:0!important}
#agent_hint p{margin:0!important;font-size:12px!important;color:#9ab1c4!important;
  letter-spacing:.01em}
#agent_chat_col:has(#agent_empty) #agent_hint{display:none!important}
/* 输入卡片更柔和 */
#agent_composer{border-radius:20px!important;border:1px solid #dfeaf6!important;
  padding:8px 10px 8px 12px!important;
  box-shadow:0 10px 30px rgba(31,78,121,.07),0 1px 2px rgba(31,78,121,.04)!important}
#agent_composer:focus-within{border-color:#8cc0e6!important;
  box-shadow:0 0 0 4px rgba(62,140,201,.12),0 10px 30px rgba(31,78,121,.07)!important}
#agent_chat_col:has(#agent_empty) #agent_composer{padding:8px 10px 8px 12px!important}
#agent_send{flex:0 0 38px!important;width:38px!important;min-width:38px!important;
  max-width:38px!important;height:38px!important;min-height:38px!important;max-height:38px!important;
  box-shadow:0 4px 12px rgba(62,140,201,.30)!important}
#agent_send::after{font-size:17px}
#agent_send:hover{filter:brightness(1.05);transform:translateY(-1px);
  box-shadow:0 6px 16px rgba(62,140,201,.34)!important}
#chat_file{border-radius:12px!important}
#chat_file:hover{border-color:#a9d0ec!important}
/* 对话区 */
#agent_chat_log .message-row{padding:6px 26px!important;margin:10px 0!important}
#agent_chat_log .bubble-wrap > *:first-child .message-row,
#agent_chat_log .bubble-wrap > *:first-child{padding-top:18px!important}
#agent_chat_log .message.user{font-size:15px!important;line-height:1.6!important}
#agent_chat_log img{border-radius:12px!important;
  box-shadow:0 6px 18px rgba(31,78,121,.12)!important}
#agent_actions button{font-size:13px!important;padding:9px 18px!important}
#agent_actions{padding:0 26px 8px!important}
/* ===== v82-3（126 号）：对话里的「创作方案卡」 ===== */
#agent_chat_log .ag-card{background:#fff!important;border:1px solid #dfeaf6!important;
  border-radius:16px!important;padding:14px 16px!important;margin:4px 0!important;
  box-shadow:0 4px 14px rgba(31,78,121,.06)!important;max-width:560px!important;
  font-size:14px!important;line-height:1.65!important;color:#1f3a52!important}
#agent_chat_log .ag-plan-head{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px}
#agent_chat_log .ag-pill{display:inline-flex;align-items:center;padding:3px 10px;
  border-radius:999px;font-size:12px;font-weight:600;background:#eef6fd;color:#2f6f9e;
  border:1px solid #dbeafa}
#agent_chat_log .ag-pill-route{background:linear-gradient(135deg,#3E8CC9,#43A8BE);
  color:#fff;border:none}
#agent_chat_log .ag-pill-cost{background:#f2fbf6;color:#2f7d5b;border-color:#d3efe0}
#agent_chat_log .ag-plan-block{padding:10px 0;border-top:1px dashed #e6eef6}
#agent_chat_log .ag-k{font-size:11.5px;font-weight:700;color:#7d95a9;letter-spacing:.06em;
  margin-bottom:4px}
#agent_chat_log .ag-lore-title{font-size:14.5px;font-weight:700;color:#17324d}
#agent_chat_log .ag-lore-gist{font-size:13px;font-weight:400;color:#6b86a0}
#agent_chat_log .ag-lore-points{margin:2px 0 4px;padding-left:18px;font-size:13px;
  color:#35546e}
#agent_chat_log .ag-lore-must{font-size:12.5px;color:#7d95a9;margin-top:2px}
#agent_chat_log .ag-must{display:inline-block;margin:2px 4px 0 0;padding:1px 7px;
  border-radius:6px;background:#fff4e8;color:#a4611f;font-size:12px;font-weight:600;
  border:1px solid #f6dfc6}
#agent_chat_log .ag-lore-cap{font-size:12.5px;color:#7d95a9;margin-top:4px}
#agent_chat_log .ag-lore-src{font-size:12px;color:#93a8ba;margin-top:4px}
#agent_chat_log .ag-idea-title{font-size:17px;font-weight:700;color:#17324d;line-height:1.4}
#agent_chat_log .ag-idea-hook{font-size:14px;color:#35546e;margin-top:2px}
#agent_chat_log .ag-idea-visual{font-size:13px;color:#6b86a0;margin-top:4px}
#agent_chat_log .ag-plan-shots ol{margin:0;padding-left:18px}
#agent_chat_log .ag-plan-shots li{margin:4px 0;font-size:13.5px}
#agent_chat_log .ag-shot-vis,#agent_chat_log .ag-shot-cap{display:block;color:#6b86a0;
  font-size:12.5px}
#agent_chat_log .ag-plan-sum{font-size:13px;color:#35546e;margin-top:8px}
#agent_chat_log .ag-steps{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:8px}
#agent_chat_log .ag-steps span{padding:2px 9px;border-radius:8px;background:#f4f9fd;
  border:1px solid #e2eef8;font-size:12px;font-weight:600;color:#35709c}
#agent_chat_log .ag-steps i{font-style:normal;color:#9db3c6;font-size:12px}
#agent_chat_log .ag-plan-foot{font-size:12px;color:#7d95a9;margin-top:8px}
#agent_chat_log .ag-plan-note{font-size:12px;color:#6b86a0;background:#f7fbfe;
  border-radius:8px;padding:6px 10px;margin-top:8px}
#agent_chat_log .ag-plan-warn{font-size:12px;color:#a4611f;margin-top:6px}
@media (max-width:900px){#agent_chat_log .ag-card{max-width:100%!important}}
/* v83-2（130 号）：左栏「细节调试」清单 + 三个跳转按钮 */
#agent_side{flex:0 0 248px!important;width:248px!important;min-width:248px!important}
#agent_side .ag-tune{border:1px solid #e3eef8;border-radius:12px;padding:8px 10px;
  background:#fbfdff;font-size:12.5px;display:flex;flex-direction:column;gap:6px}
#agent_side .ag-tune-row{display:flex;gap:6px;align-items:baseline;min-width:0}
#agent_side .ag-tune-k{color:#7d95a9;flex:0 0 auto}
#agent_side .ag-tune-v{color:#22405a;overflow:hidden;text-overflow:ellipsis;
  white-space:nowrap;min-width:0}
#agent_side .ag-tune-empty{color:#8aa2b6;line-height:1.6;display:block}
#agent_tune_title p{margin:14px 4px 2px!important;font-size:12px!important;
  font-weight:700!important;color:#1E3A52!important}
#agent_tune_row{gap:6px!important;flex-wrap:nowrap!important}
#agent_side .ag-tune-btn{font-size:12px!important;padding:4px 8px!important;
  min-height:0!important;height:30px!important;border-radius:9px!important;
  background:#fff!important;border:1px solid #dbeafa!important;color:#35709c!important;
  box-shadow:none!important;width:100%!important;white-space:nowrap!important}
/* Gradio 按钮默认 min-width:160px，两个并排会顶出 248px 的左栏，这里放开 */
#agent_tune_row .ag-tune-btn{min-width:0!important;flex-grow:1!important;
  flex-basis:0!important;padding:4px 6px!important}
#agent_side .ag-tune-btn:hover{background:#eef6fc!important;border-color:#b9d7ee!important}
#agent_side .ag-tune-note p{font-size:11px;color:#95aabd;margin:0;line-height:1.5}
#agent_side .ag-tune-divider{margin:2px 0 0!important}
#agent_side .ag-tune-divider p{margin:0!important;font-size:11px!important;color:#e3eef8!important}
@media (max-width:900px){#agent_side{display:none!important}}
/* ===== v85-134：助手等待反馈（藏掉 Gradio 原生 processing 浮层 + 自己的「正在想…」气泡） ===== */
/* 助手区不用原生 status tracker（会叠在左栏「细节调试」/输入框占位字上，还画一圈蓝框） */
#agent_desk [data-testid="status-tracker"],
#agent_desk .wrap.generating,
#agent_desk .eta-bar{display:none!important}
/* 发送后 / 正在出图：hero 先藏（用户气泡已经在上面了，别同屏），发送键禁用感 + 转圈 */
#agent_desk.ag-busy #agent_empty{display:none!important}
/* hero 还在 DOM 里时，别让 :has(#agent_empty) 那套把对话列继续居中/藏起来 */
#agent_desk.ag-busy #agent_chat_col:has(#agent_empty){justify-content:flex-start!important}
#agent_desk.ag-busy #agent_chat_col:has(#agent_empty) #agent_chat_log{display:flex!important}
#agent_desk.ag-busy #agent_chat_col:has(#agent_empty) #agent_composer{margin-top:auto!important}
#agent_desk.ag-busy #agent_send{pointer-events:none!important;opacity:.55!important}
#agent_desk.ag-busy #agent_send::after{display:inline-block;
  animation:agSpin 1s linear infinite}
#agent_desk.ag-busy #agent_send svg{animation:agSpin 1s linear infinite!important}
@keyframes agSpin{to{transform:rotate(360deg)}}
/* 「正在想…」气泡：默认不在；busy 时贴在对话区底部的小胶囊（不盖输入框） */
#agent_desk .ag-thinking{display:none}
#agent_desk.ag-busy .ag-thinking{display:inline-flex;align-items:center;gap:8px;
  margin:2px 26px 8px;padding:7px 14px;border-radius:14px;background:#eef5fb;
  color:#5c7d98;font-size:13px;line-height:1.4;width:fit-content;
  border:1px solid #dcebf7}
#agent_desk .ag-thinking .dot{width:5px;height:5px;border-radius:50%;background:#79a6c8;
  animation:agBlink 1.2s infinite ease-in-out}
#agent_desk .ag-thinking .dot:nth-child(2){animation-delay:.2s}
#agent_desk .ag-thinking .dot:nth-child(3){animation-delay:.4s}
@keyframes agBlink{0%,80%,100%{opacity:.25}40%{opacity:1}}
"""

SCENE_STYLE = "风格化"
SCENE_COMPOSE = "多元素合成"
SCENE_COLOR = "智能调色"
SCENE_MEME = "梗图"
SCENE_ELEMENT = "元素风格化"
# (显示名, 值)：显示名压到 4 字内，值保持原样给 scene_updates / SCENARIO_ALIASES 用
SCENE_CHOICES = [
    (SCENE_STYLE, SCENE_STYLE),
    ("合成", SCENE_COMPOSE),
    ("调色", SCENE_COLOR),
    (SCENE_MEME, SCENE_MEME),
    ("元素", SCENE_ELEMENT),
]
COMPOSE_STYLE_CHOICE = ("不指定（按描述）", "")

SCENARIO_ALIASES = {
    "风格化": "style",
    "style": "style",
    "多元素合成": "compose",
    "compose": "compose",
    "智能调色": "color",
    "color": "color",
    "梗图": "meme",
    "meme": "meme",
    "元素风格化": "element",
    "element": "element",
}


def scene_updates(scene, choices, default_style):
    """切换场景时返回 6 个 gr.update，顺序固定：

    input_image, compose_files, compose_hint,
    style_dropdown, max_images_slider, goal_box

    （99 号：取消「轻量/彻底」档位控件，返回列表里不再有 mode_radio）
    """
    kind = SCENARIO_ALIASES.get(str(scene or "").strip())
    if kind is None:
        raise gr.Error(f"不认识的场景：{scene}")

    if kind == "compose":
        return (
            gr.update(label="① 上传原图（风格化）", visible=False),
            gr.update(
                label="① 参考图（1–3 张，顺序：主角 → 场景 → 元素）",
                visible=True,
            ),
            gr.update(
                value="参考图顺序：第 1 张当主角，其余当场景/元素；当前单方案只出 1 张。",
                visible=True,
            ),
            gr.update(
                label="② 风格（可留空）",
                choices=[COMPOSE_STYLE_CHOICE] + list(choices),
                value="",
                visible=True,
            ),
            gr.update(value=1, interactive=False),
            gr.update(
                label="一句话描述（必填：合成什么）",
                placeholder="把主角和卡皮巴拉合成到雨夜街头，电影感",
            ),
        )
    if kind == "color":
        return (
            gr.update(label="① 上传原图（调色）", visible=True),
            gr.update(label="① 参考图（1–3 张，顺序：主角 → 场景 → 元素）", visible=False),
            gr.update(visible=False),
            gr.update(visible=False),
            gr.update(value=1, interactive=False),
            gr.update(
                label="一句话描述（可选，调色方向）",
                placeholder="调暖一点，暗角重一些，略微提亮",
            ),
        )
    if kind == "meme":
        return (
            gr.update(label="① 上传原图（风格化）", visible=False),
            gr.update(label="① 参考图（1–2 张：主角 → 梗元素）", visible=True),
            gr.update(
                value="第 1 张当主角，第 2 张当梗元素；最多 2 张。",
                visible=True,
            ),
            gr.update(choices=list(choices), value=default_style),
            gr.update(value=2, interactive=True),
            gr.update(
                label="一句话描述（必填：梗图主题/主角）",
                placeholder="做一张主角在雨夜街头抱猫的梗图",
            ),
        )
    if kind == "element":
        return (
            gr.update(label="① 上传元素图（单个主体）", visible=True),
            gr.update(label="① 参考图（1–3 张，顺序：主角 → 场景 → 元素）", visible=False),
            gr.update(visible=False),
            gr.update(
                label="② 风格（换画风）",
                choices=list(choices),
                value=default_style,
                visible=True,
            ),
            gr.update(value=1, interactive=False),
            gr.update(
                label="一句话描述（可选：元素补充）",
                placeholder="保留造型，背景干净一点",
            ),
        )
    return (
        gr.update(label="① 上传原图（风格化）", visible=True),
        gr.update(label="① 参考图（1–3 张，顺序：主角 → 场景 → 元素）", visible=False),
        gr.update(visible=False),
        gr.update(
            label="② 风格（必选）",
            choices=list(choices),
            value=default_style,
            visible=True,
        ),
        gr.update(value=2, interactive=True),
        gr.update(
            label="一句话描述（可选）",
            placeholder="把这张图改成水彩，暖色胶片、低饱和",
        ),
    )


def _on_scene_change(scene, choices, default_style, auto_goal="", goal_text=""):
    """切场景：更新控件可见性；若描述框里是上次自动填入的内容，清空它。

    只有描述与「自动填入值」完全一致才清；用户改过一个字就保留。
    返回 7 个值：input_image, compose_files, compose_hint, style_dropdown,
    max_images_slider, goal_box, auto_goal。
    """
    updates = scene_updates(scene, choices, default_style)
    goal_now = str(goal_text or "").strip()
    auto_now = str(auto_goal or "").strip()
    should_clear = bool(goal_now) and goal_now == auto_now

    goal_update = updates[5]
    if should_clear:
        # 清空时保留该场景的标签与默认提示语，避免描述框变空白
        cleared = dict(goal_update)
        cleared["value"] = ""
        goal_update = gr.update(**cleared)
    return (
        updates[0],
        updates[1],
        updates[2],
        updates[3],
        updates[4],
        goal_update,
        gr.update(value="" if should_clear else str(auto_goal or "")),
    )


# session_id → AgentRuntime；runtime 不可 deepcopy，只能放模块级
_RUNTIMES: dict[str, AgentRuntime] = {}
MAX_RUNTIMES = 50


# ----------------------------------------------------------------------
# 表单 → Brief
# ----------------------------------------------------------------------


def _style_names() -> list[str]:
    try:
        return [item.get("name", "") for item in style_lab.list_styles() if item.get("name")]
    except Exception:
        return []


def build_brief_from_form(
    *,
    goal: str,
    style: str,
    hard_labels: list[str],
    extra: str,
    max_images: int,
    input_path: str | None = None,
    input_paths: list[str] | None = None,
    scenario: str = SCENE_STYLE,
    style_names: list[str] | None = None,
    hotspot_id: str | None = None,
) -> Brief:
    """把面板表单转成校验过的 Brief（style / compose / color / meme 四种场景）。

    99 号：表单不再有「强度」档位（取消轻量/彻底），一律标准渲染。
    """
    kind = SCENARIO_ALIASES.get(str(scenario or "").strip())
    if kind is None:
        raise AgentUIError(f"不认识的场景：{scenario}")

    candidate = None
    if hotspot_id:
        candidate = hotspot_mod.get_candidate(str(hotspot_id))
        if candidate is None:
            raise AgentUIError(f"热点不存在或已被过滤：{hotspot_id}")

    goal_text = str(goal or "").strip()
    style_text = str(style or "").strip()

    # 只在用户没写的时候用热点补，不覆盖用户原话；调色不吃 goal/style
    if candidate is not None:
        if not goal_text and kind != "color":
            goal_text = hotspot_mod.to_goal(candidate)
        if not style_text and kind != "color":
            candidate_style = str(candidate.get("style") or "").strip()
            if candidate_style and (style_names is None or candidate_style in style_names):
                style_text = candidate_style

    if kind == "style":
        if not input_path:
            raise AgentUIError("请先上传一张原图")
        inputs = [str(input_path)]
        if not goal_text and not style_text:
            raise AgentUIError("请选择风格或写一句描述")
        text = goal_text or f"把这张图改成{style_text}"
    elif kind == "color":
        if not input_path:
            raise AgentUIError("请先上传一张原图")
        inputs = [str(input_path)]
        if not goal_text:
            goal_text = "做一次轻修"
        text = goal_text
    elif kind == "element":
        if not input_path:
            raise AgentUIError("请先上传一张元素图")
        inputs = [str(input_path)]
        if not goal_text:
            goal_text = "保持造型，换成所选风格"
        text = goal_text
    elif kind == "meme":
        inputs = [str(item) for item in (input_paths or []) if str(item).strip()]
        if not inputs and input_path:
            inputs = [str(input_path)]
        if not (1 <= len(inputs) <= 2):
            raise AgentUIError(f"梗图需要 1–2 张参考图，当前 {len(inputs)} 张")
        if not goal_text:
            raise AgentUIError("请写一句梗图主题")
        text = goal_text
    else:
        inputs = [str(item) for item in (input_paths or []) if str(item).strip()]
        if not inputs and input_path:
            inputs = [str(input_path)]
        if not (1 <= len(inputs) <= 3):
            raise AgentUIError(f"多元素合成需要 1–3 张参考图，当前 {len(inputs)} 张")
        if not goal_text:
            raise AgentUIError("请用一句话描述要合成什么")
        text = goal_text

    brief = parse_brief(text, inputs=inputs, style_names=style_names)

    brief.scenario = kind
    if kind == "color":
        brief.style = ""
        brief.style_hint = ""
    else:
        brief.style = style_text or brief.style
        brief.style_hint = brief.style

    if kind in ("color", "element"):
        brief.mode = "标准"
    else:
        brief.mode = "标准"

    requirements: list[str] = []
    for label in hard_labels or []:
        value = HARD_OPTIONS.get(str(label))
        if value and value not in requirements:
            requirements.append(value)
    brief.hard_requirements = requirements

    extra_raw = str(extra or "").strip()
    if not extra_raw and candidate is not None:
        extra_raw = str(candidate.get("meme_point") or "").strip()
    extra_text = (extra_raw or goal_text or text).strip()

    if kind in ("compose", "meme"):
        prompt_text = (
            "；".join([goal_text, extra_text])
            if extra_text and extra_text != goal_text
            else goal_text
        )
        if kind == "meme":
            try:
                count = int(max_images)
            except (TypeError, ValueError):
                raise AgentUIError("最多生成张数必须是 1–2 的整数") from None
            if count not in (1, 2):
                raise AgentUIError(f"梗图一次只能生成 1–2 张，当前 {count} 张")
            brief.max_images = count
        else:
            # A2-1 单方案只出 1 张
            brief.max_images = 1
        brief.extra = {
            "raw": goal_text,
            "extra_text": extra_text,
            "compose_prompt": prompt_text,
        }
    elif kind in ("color", "element"):
        brief.max_images = 1
        brief.extra = {"raw": goal_text, "extra_text": extra_text}
    else:
        try:
            brief.max_images = int(max_images)
        except (TypeError, ValueError):
            raise AgentUIError("最多生成张数必须是 1–4 的整数") from None
        brief.extra = {"raw": goal_text or text, "extra_text": extra_text}

    brief.hotspot = candidate or {}
    return validate_brief(brief)


# ----------------------------------------------------------------------
# 文案
# ----------------------------------------------------------------------


_TIER_RANK = {"unreliable": 0, "beta": 1, "ok": 2}


def style_warning(style: str, has_input: bool) -> str:
    """按 policy 的 reliability 给风格弱点提醒；无风险返回空串。"""
    name = str(style or "").strip()
    if not name:
        return ""

    tiers = []
    for spec in policy.MODELS.values():
        if str(getattr(spec, "kind", "")) != "image":
            continue
        reliability = getattr(spec, "reliability", {}) or {}
        tier = reliability.get(name)
        if tier:
            tiers.append(tier)

    if not tiers:
        return ""

    # 取最弱档位：任一模型不稳就提醒，避免用户被最强模型的口碑误导
    worst = min(tiers, key=lambda item: _TIER_RANK.get(item, 3))
    if worst == "unreliable":
        if not has_input:
            return ""
        return f"⚠ 「{name}」对参考图人像不稳（模型已知弱点），建议改用水彩 / 古典油画"
    if worst == "beta":
        return f"「{name}」效果偏波动，出图后建议看一眼评审结果"
    return ""


def format_plan(card: dict) -> str:
    """计划卡 Markdown（99 号：最前面先亮创意概念，再列计划；111 号：命中的梗先解释一句）。"""
    steps = card.get("steps") or []
    lines: list[str] = []
    lore = card.get("lore") or {}
    if isinstance(lore, dict) and lore.get("title"):
        card_text = researcher.format_card(lore)
        if card_text:
            lines.append(card_text)
            lines.append("")
    concept = card.get("concept") or {}
    if isinstance(concept, dict) and (concept.get("title") or concept.get("hook")):
        title = str(concept.get("title") or "").strip()
        hook = str(concept.get("hook") or "").strip()
        visual = str(concept.get("visual") or "").strip()
        # 101 号：带 route 的新概念先亮路线徽标；99 号老概念（无 route）保持原样
        route = str(concept.get("route") or "").strip()
        if route:
            lines.append(_route_label(route, str(concept.get("meme_source") or "")))
        head = f"**创意**：《{title}》" if title else "**创意**"
        if hook:
            head += f"—— {hook}"
        lines.append(head)
        if visual:
            lines.append(f"> 画面：{visual}")
        lines.append("")
    # 120 号：命中梗卡时告诉用户「想要真人脸反差该怎么加」（合规红线不自动换脸）
    if isinstance(lore, dict) and lore.get("title"):
        lines.append(
            "> 💡 想加真人/明星脸或某个特定人物的反差梗："
            "自己上传那张脸的参考图后再提需求（走参考生成；产品不自动给真人换脸）。"
        )
        lines.append("")
    lines += [f"**计划**：{card.get('summary', '')}", ""]
    shots = card.get("shots") or []
    if shots:
        # 110 号：组图先给分镜表，再列执行步骤
        lines.append(f"**分镜（{len(shots)} 张）**：")
        for index, shot in enumerate(shots, start=1):
            title = str(shot.get("title") or "").strip()
            visual = str(shot.get("visual") or "").strip()[:26]
            caption = str(shot.get("caption") or "").strip()
            row = f"{index}. {title}｜画面：{visual}" if title else f"{index}. 画面：{visual}"
            if caption:
                row += f"｜字幕：{caption}"
            lines.append(row)
        lines.append("")
    for index, step in enumerate(steps, start=1):
        detail = step.get("detail") or ""
        lines.append(f"{index}. {step.get('title', '')}（{detail}）")
    lines.append("")

    estimate = card.get("estimate") or {}
    latency = estimate.get("latency_s") or (0, 0)
    low, high = int(latency[0]), int(latency[1])
    lines.append(
        f"**预估**：{int(estimate.get('images', 0))} 张 / "
        f"¥{float(estimate.get('cost_cny', 0.0)):.2f} / {low}–{high} 秒"
    )
    budget = card.get("budget") or {}
    lines.append(
        f"**预算**：最多 {int(budget.get('max_images', 0))} 张 / "
        f"¥{float(budget.get('max_cost_cny', 0.0)):.2f} / "
        f"{int(budget.get('max_seconds', 0))} 秒"
    )
    warning = style_warning(card.get("style", ""), bool(card.get("has_input")))
    if warning:
        lines.append("")
        lines.append(warning)
    return "\n".join(lines)


# ----------------------------------------------------------------------
# 126 号：对话里的「创作方案卡」（结构化 HTML，气泡里不再是裸 Markdown）
# ----------------------------------------------------------------------

IMAGE_STEP_IDS = frozenset(("style", "color", "compose", "meme", "create", "element", "series"))
_STEP_ORDER = (
    ("caption", "叠字幕"),
    ("critic", "审图"),
    ("deliver", "保存到作品库"),
)


def _esc(value) -> str:
    """HTML 转义（卡片里所有动态文本都过这里）。"""
    return html.escape(str(value or ""), quote=True)


def _plain(value) -> str:
    """梗卡里常带 `**重点**` 这种 Markdown 加粗，进 HTML 前先去星号再转义。"""
    return _esc(str(value or "").replace("**", ""))


def _route_text(route: str, meme_source: str = "") -> str:
    """1157 的 Markdown 路线标签 → 卡片徽标文案（去掉 `**路线**：`）。"""
    label = _route_label(route, meme_source)
    return label.split("：", 1)[-1] if "：" in label else label


def _step_chips(steps) -> str:
    """只留用户能理解的四个词；detail 一律不输出。"""
    ids = {str(step.get("id") or "") for step in (steps or []) if isinstance(step, dict)}
    labels: list[str] = []
    if ids & IMAGE_STEP_IDS:
        labels.append("出图")
    for step_id, text in _STEP_ORDER:
        if step_id in ids:
            labels.append(text)
    if not labels:
        return ""
    body: list[str] = []
    for index, label in enumerate(labels):
        if index:
            body.append("<i>→</i>")
        body.append(f"<span>{_esc(label)}</span>")
    return '<div class="ag-steps">' + "".join(body) + "</div>"


def _lore_html(lore) -> str:
    if not isinstance(lore, dict) or not str(lore.get("title") or "").strip():
        return ""
    parts = ['<div class="ag-plan-block ag-plan-lore">', '<div class="ag-k">🎯 我理解的梗</div>']
    title = f"《{_plain(lore.get('title'))}》"
    gist = str(lore.get("gist") or "").strip()
    if gist:
        title += f'<span class="ag-lore-gist">—— {_plain(gist)}</span>'
    parts.append(f'<div class="ag-lore-title">{title}</div>')
    points = [str(item).strip() for item in (lore.get("points") or []) if str(item).strip()][:3]
    if points:
        parts.append(
            '<ul class="ag-lore-points">'
            + "".join(f"<li>{_plain(item)}</li>" for item in points)
            + "</ul>"
        )
    must = [str(item).strip() for item in (lore.get("must_include") or []) if str(item).strip()][:6]
    if must:
        parts.append(
            '<div class="ag-lore-must">画面要有：'
            + "".join(f'<span class="ag-must">{_plain(item)}</span>' for item in must)
            + "</div>"
        )
    captions = [
        str(item).strip() for item in (lore.get("captions") or []) if str(item).strip()
    ][:3]
    if captions:
        parts.append(f'<div class="ag-lore-cap">字幕备选：{_plain(" / ".join(captions))}</div>')
    if str(lore.get("source") or "") == "web" and lore.get("sources"):
        hosts: list[str] = []
        for url in lore["sources"]:
            host = urlparse(str(url)).netloc
            if host and host not in hosts:
                hosts.append(host)
        if hosts:
            checked = str(lore.get("checked_at") or "")
            parts.append(
                f'<div class="ag-lore-src">来源（联网检索 · {_esc(checked)}）：{_esc("、".join(hosts))}</div>'
            )
    parts.append("</div>")
    return "".join(parts)


def _idea_html(concept) -> str:
    if not isinstance(concept, dict):
        return ""
    title = str(concept.get("title") or "").strip()
    hook = str(concept.get("hook") or "").strip()
    visual = str(concept.get("visual") or "").strip()
    if not (title or hook):
        return ""
    parts = ['<div class="ag-plan-block ag-plan-idea">', '<div class="ag-k">创意</div>']
    if title:
        parts.append(f'<div class="ag-idea-title">《{_esc(title)}》</div>')
    if hook:
        parts.append(f'<div class="ag-idea-hook">{_esc(hook)}</div>')
    if visual:
        parts.append(f'<div class="ag-idea-visual">画面：{_esc(visual)}</div>')
    parts.append("</div>")
    return "".join(parts)


def _shots_html(shots) -> str:
    rows = [shot for shot in (shots or []) if isinstance(shot, dict)]
    if not rows:
        return ""
    items: list[str] = []
    for shot in rows:
        title = str(shot.get("title") or "").strip()
        visual = str(shot.get("visual") or "").strip()
        caption = str(shot.get("caption") or "").strip()
        item = f"<b>{_esc(title)}</b>" if title else ""
        if visual:
            item += f'<span class="ag-shot-vis">画面：{_esc(visual)}</span>'
        if caption:
            item += f'<span class="ag-shot-cap">字幕：{_esc(caption)}</span>'
        items.append(f"<li>{item}</li>")
    return (
        '<div class="ag-plan-block ag-plan-shots">'
        f'<div class="ag-k">分镜（{len(rows)} 张）</div>'
        "<ol>" + "".join(items) + "</ol></div>"
    )


def render_plan_card(card: dict) -> str:
    """126 号：把计划渲染成一张结构化 HTML 卡片；坏 card 返回空串，绝不抛异常。"""
    try:
        return _render_plan_card(card)
    except Exception:
        return ""


def _render_plan_card(card) -> str:
    data = card if isinstance(card, dict) else {}
    concept = data.get("concept") or {}
    lore = data.get("lore") or {}
    estimate = data.get("estimate") or {}
    budget = data.get("budget") or {}

    images = int(estimate.get("images", 0) or 0)
    cost = float(estimate.get("cost_cny", 0.0) or 0.0)
    latency = estimate.get("latency_s") or (0, 0)
    low, high = int(latency[0]), int(latency[1])
    aspect = str(data.get("aspect") or "").strip() or "1:1"
    summary = str(data.get("summary") or "").strip()

    head: list[str] = ['<div class="ag-plan-head">']
    route = str((concept or {}).get("route") or "") if isinstance(concept, dict) else ""
    if route:
        head.append(
            f'<span class="ag-pill ag-pill-route">{_esc(_route_text(route, str(concept.get("meme_source") or "")))}</span>'
        )
    head.append(f'<span class="ag-pill">{images} 张 · {_esc(aspect)}</span>')
    head.append(f'<span class="ag-pill ag-pill-cost">≈ ¥{cost:.2f} · {low}–{high} 秒</span>')
    head.append("</div>")

    body: list[str] = []
    body.append(_lore_html(lore))
    body.append(_idea_html(concept))
    body.append(_shots_html(data.get("shots")))
    if summary:
        body.append(f'<div class="ag-plan-sum">计划：{_esc(summary)}</div>')
    body.append(_step_chips(data.get("steps")))
    body.append(
        '<div class="ag-plan-foot">'
        f"预估：{images} 张 / ¥{cost:.2f} / {low}–{high} 秒 · "
        f"预算上限：最多 {int(budget.get('max_images', 0) or 0)} 张 / "
        f"¥{float(budget.get('max_cost_cny', 0.0) or 0.0):.2f} / "
        f"{int(budget.get('max_seconds', 0) or 0)} 秒"
        "</div>"
    )
    if isinstance(lore, dict) and str(lore.get("title") or "").strip():
        body.append(
            '<div class="ag-plan-note">💡 想加真人/明星脸或某个特定人物的反差梗：'
            "自己上传那张脸的参考图后再提需求（走参考生成；产品不自动给真人换脸）。</div>"
        )
    warning = style_warning(data.get("style", ""), bool(data.get("has_input")))
    if warning:
        body.append(f'<div class="ag-plan-warn">{_esc(warning)}</div>')

    return '<div class="ag-card ag-plan">' + "".join(head) + "".join(body) + "</div>"


# v83-2（130 号）：左栏「细节调试」清单 —— 只读展示本次创作的 6 个关键细节
TUNE_SCENE_LABELS = {
    "style": "风格化",
    "compose": "合成",
    "color": "调色",
    "meme": "梗图",
    "element": "元素",
    "create": "自由创作",
}
TUNE_EMPTY = "聊一句、出了方案后，这里会出现能点着改的细节。"


def _tune_text(value) -> str:
    """把任意来源的值收成一行短文本（不转义，输出时统一过 _esc）。"""
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).replace("**", "").strip()


def render_tune_box(pending) -> str:
    """把 chat_state 渲染成左栏「细节调试」清单（纯函数，坏数据一律降级为空态）。"""
    try:
        state = pending if isinstance(pending, dict) else {}
        intent = state.get("intent") if isinstance(state.get("intent"), dict) else {}
        rows = []

        scene = str(intent.get("scenario") or "").strip()
        if scene:
            rows.append(("场景", TUNE_SCENE_LABELS.get(scene, scene)))

        style = _tune_text(state.get("style")) or _tune_text(intent.get("style"))
        if style:
            rows.append(("风格", style))

        count = 0
        shots = state.get("shots")
        if isinstance(shots, list):
            count = len([row for row in shots if isinstance(row, dict)])
        if not count:
            try:
                count = int(intent.get("shots") or 0)
            except Exception:
                count = 0
        aspect = str(intent.get("aspect") or "").strip()
        amount = " · ".join(part for part in (f"{count} 张" if count else "", aspect) if part)
        if amount:
            rows.append(("数量·画幅", amount))

        hards = state.get("hards")
        if isinstance(hards, (list, tuple)):
            hard_text = "、".join(_tune_text(item) for item in hards if _tune_text(item))
            if hard_text:
                rows.append(("硬要求", hard_text))

        caption = ""
        if isinstance(shots, list):
            for row in shots:
                if isinstance(row, dict) and _tune_text(row.get("caption")):
                    caption = _tune_text(row.get("caption"))
                    break
        if not caption:
            lore = state.get("lore")
            if isinstance(lore, dict):
                captions = lore.get("captions")
                if isinstance(captions, (list, tuple)) and captions:
                    caption = _tune_text(captions[0])
        if caption:
            rows.append(("字幕", caption))

        concept = state.get("concept") if isinstance(state.get("concept"), dict) else {}
        title = _tune_text(concept.get("title"))
        if title:
            rows.append(("创意", title))

        rows = rows[:6]
        if not rows:
            return f'<div class="ag-tune ag-tune-empty">{_esc(TUNE_EMPTY)}</div>'
        body = "".join(
            f'<div class="ag-tune-row"><span class="ag-tune-k">{_esc(key)}</span>'
            f'<span class="ag-tune-v">{_esc(value)}</span></div>'
            for key, value in rows
        )
        return f'<div class="ag-tune">{body}</div>'
    except Exception:
        return f'<div class="ag-tune ag-tune-empty">{_esc(TUNE_EMPTY)}</div>'



def _produced_label(summary: dict) -> str:
    """统一“出了几张”的口径：本地 PIL 处理也算 1 张，不写“生成 0 张”。"""
    images = int(summary.get("images_used") or 0)
    if images > 0:
        return f"生成 {images} 张"
    if str(summary.get("status") or "") == "done" and summary.get("final"):
        return "本地处理 1 张"
    return "生成 0 张"


FAILURE_RULES = (
    (("预算", "Budget"), "预算不够", "超过本次张数/金额/时长上限", ["减少张数", "稍后重试"]),
    (
        ("超时", "timeout", "429", "5xx", "连接"),
        "服务没响应",
        "模型服务超时或限流",
        ["稍后重试", "先用演练模式"],
    ),
    (("没有输入图",), "少了参考图", "没上传图或上传失败", ["上传 1 张图"]),
)

# 99 号：取消轻量/彻底后，失败说明不再分档位说话
HARD_FAILURE_RULES = (
    (("no_face_change",), "脸变了", "模型改了五官", ["勾上「不改脸」", "换一张底图再试"]),
    (("no_text",), "出现文字", "模型在画面里加了字", ["勾上「不加字」", "换一张底图再试"]),
    (("no_extra_limbs",), "多手多脚", "姿态被改坏", ["勾上「不出现多手多脚」", "换一张底图再试"]),
)


def explain_failure(summary: dict) -> tuple[str, str, list[str]]:
    """返回 (标题, 原因, 建议动作)。不读网络，只看 summary。"""
    summary = dict(summary or {})
    error = str(summary.get("error") or "")
    verdict = summary.get("verdict") or {}
    hard_fails = [str(item) for item in (verdict.get("hard_fails") or [])]
    mock_note = "（演练模式未做画面评审）" if verdict.get("method") == "mock" else ""

    for keys, title, reason, cues in FAILURE_RULES:
        if any(key in error for key in keys):
            return title, reason, list(cues)

    for keys, title, reason, cues in HARD_FAILURE_RULES:
        if any(key in hard_fails for key in keys):
            return title, reason + mock_note, list(cues)

    return "没过评审", "画面和描述差距大" + mock_note, ["换一个风格", "降为 1 张"]


def format_summary(summary: dict) -> str:
    """状态卡片 Markdown：只描述，不拼图片。"""
    status = str(summary.get("status") or "")
    label = STATUS_LABELS.get(status, status or "未知")
    images = int(summary.get("images_used") or 0)
    attempts = summary.get("attempts") or []
    verdict = summary.get("verdict") or {}

    lines: list[str] = []
    if status == "done":
        parts = [f"**{label}**", _produced_label(summary)]
        passed = [row for row in attempts if row.get("passed")]
        finals = [str(item) for item in (summary.get("finals") or [])]
        series_mode = len(finals) > 1 or bool(summary.get("shots"))
        if series_mode:
            # 110 号验收修复：组图的 attempts 是「第几张」不是「第几次」——改说“x/y 张过审”，别说成“第 3 次通过”
            rows = [row for row in attempts if row.get("image")]
            if rows:
                ok = sum(1 for row in rows if row.get("passed"))
                parts.append(f"{ok}/{len(rows)} 张过审")
        elif passed:
            row = passed[-1]
            score = row.get("score")
            if score is None:
                parts.append(f"第 {row.get('attempt')} 次通过")
            else:
                parts.append(f"第 {row.get('attempt')} 次通过（{score} 分）")
        final_name = Path(str(summary.get("final"))).name if summary.get("final") else ""
        if len(finals) > 1:
            # 108 号：组图一张卡里说清楚「一共几张」
            parts.append(f"成品：{len(finals)} 张（{Path(finals[0]).name} 等）")
        elif final_name:
            parts.append(f"成品：{final_name}")
        line = " · ".join(parts)
        if verdict.get("method") == "mock" or summary.get("mock"):
            line += "（演练模式：未做画面评审）"
        lines.append(line)
    elif status == "failed":
        title, reason, cues = explain_failure(summary)
        lines.append(f"**未通过** · {title}：{reason}")
        if cues:
            lines.append(f"> 建议：{'、'.join(cues)}")
        lines.append(f"已生成 {images} 张")
    else:
        lines.append(f"**{label}** · 已生成 {images} 张")

    if summary.get("error"):
        lines.append(f"> 错误：{summary['error']}")
    # 119 号：组级体检提醒（画幅不统一 / 未过审 / 没出成）
    warnings = [str(item) for item in (summary.get("series_warnings") or []) if str(item).strip()]
    if warnings:
        lines.append("> ⚠️ " + "；".join(warnings) + "（可回一句「重画第 N 张」单独补）")
    return "\n".join(lines)


def format_meta(summary: dict) -> str:
    """一行运行信息。"""
    mode = "演练" if summary.get("mock") else "真实"
    tail = " · 提示词 AI 改写" if summary.get("prompt_source") == "llm" else " · 提示词 规则模板"
    return (
        f"{summary.get('run_id', '')} · {_produced_label(summary)} · "
        f"¥{float(summary.get('cost_used_cny') or 0.0):.2f} · "
        f"用时 {float(summary.get('seconds') or 0.0):.1f} 秒 · {mode}"
    ) + tail


def gallery_paths(summary: dict) -> list[str]:
    """每次尝试的图片路径，只保留真实存在的文件。"""
    paths: list[str] = []
    for row in summary.get("attempts") or []:
        image = str(row.get("image") or "")
        if image and Path(image).is_file():
            paths.append(image)
    return paths


# ----------------------------------------------------------------------
# 会话表
# ----------------------------------------------------------------------


def remember_runtime(session_id: str, runtime: AgentRuntime) -> None:
    """登记 runtime；超过上限按插入顺序淘汰最旧的。"""
    _RUNTIMES[str(session_id)] = runtime
    while len(_RUNTIMES) > MAX_RUNTIMES:
        _RUNTIMES.pop(next(iter(_RUNTIMES)), None)


def runtime_for_session(session_id: str) -> AgentRuntime | None:
    return _RUNTIMES.get(str(session_id or ""))


# ----------------------------------------------------------------------
# 事件回调
# ----------------------------------------------------------------------


def hotspot_choices(limit: int = 20) -> list[tuple[str, str]]:
    """[(label, id), ...]，只取安全候选；空库返回 []。"""
    try:
        items = hotspot_mod.load_candidates(limit=limit)
    except Exception:
        return []
    return [(hotspot_mod.label(item), item["id"]) for item in items if item.get("id")]


def _hotspot_values(
    hotspot_id,
    direction_label,
    goal,
    style,
    extra,
    *,
    overwrite: bool = False,
):
    """返回 (goal, style, extra, hint)；找不到热点抛 AgentUIError。

    overwrite=False 用“起稿按钮”语义（只补空字段）；
    overwrite=True 用“切换方向”语义（显式重写 goal / extra）。
    """
    if not hotspot_id:
        raise AgentUIError("请先选择一个热点")

    candidate = hotspot_mod.get_candidate(str(hotspot_id))
    if candidate is None:
        raise AgentUIError("热点不存在或已被过滤")

    directions = hotspot_mod.suggest_directions(candidate)
    if not directions:
        raise AgentUIError("这个热点没有可用的创作方向")

    chosen = directions[0]
    if direction_label:
        for item in directions:
            if item["label"] == direction_label:
                chosen = item
                break

    goal_text = str(goal or "").strip()
    style_text = str(style or "").strip()
    extra_text = str(extra or "").strip()

    if overwrite or not goal_text:
        goal_text = chosen["goal"]
    if overwrite or not extra_text:
        extra_text = chosen["extra"]

    if not style_text:
        candidate_style = str(candidate.get("style") or "").strip()
        if candidate_style and candidate_style in _style_names():
            style_text = candidate_style

    event = str(candidate.get("event") or "当下热点")[:40]
    hint = f"热点：{event}｜方向：{chosen['label']}"
    return goal_text, style_text, extra_text, hint


def _on_hotspot_apply(hotspot_id, goal, style, extra):
    try:
        goal_text, style_text, extra_text, hint = _hotspot_values(
            hotspot_id, None, goal, style, extra
        )
        candidate = hotspot_mod.get_candidate(str(hotspot_id))
        directions = hotspot_mod.suggest_directions(candidate)
    except AgentUIError as exc:
        raise gr.Error(str(exc)) from None

    labels = [item["label"] for item in directions]
    # 只有真的替用户填了描述才记进 auto_goal；用户原话被保留时不记，避免切场景误清
    auto_value = goal_text if goal_text != str(goal or "").strip() else ""
    return (
        gr.update(choices=labels, value=(labels[0] if labels else None), visible=bool(labels)),
        goal_text,
        style_text,
        extra_text,
        hint,
        auto_value,
    )


def _on_direction_change(hotspot_id, direction_label, goal, style, extra):
    try:
        goal_text, _, extra_text, hint = _hotspot_values(
            hotspot_id, direction_label, goal, style, extra, overwrite=True
        )
    except AgentUIError as exc:
        raise gr.Error(str(exc)) from None
    return goal_text, extra_text, hint


EXAMPLE_GOAL = "把这张图改成 3D 皮克斯风格，保留人物特征，画面干净"

# A5-1：三条体验脚本 —— 文案 / 内置示例图 / 开场白（点一下自动走完整次）
GUIDED_SCRIPTS = (
    {
        "text": "做一张水彩头像",
        "sample": "style_sample_portrait.jpg",
        "intro": "🎬 体验脚本 · 风格化：已经帮你放好示例原图，按「水彩」出图，全程自动走一遍。",
    },
    {
        "text": "来张梗图",
        "sample": "style_sample_corgi.jpg",
        "intro": "🎬 体验脚本 · 梗图：已经帮你放好示例图（柯基），用热梗库配一版梗图。",
    },
    {
        "text": "把这张图调成电影感",
        "sample": "style_sample_lake.jpg",
        "intro": "🎬 体验脚本 · 电影感：已经帮你放好示例风景图，按「电影感」风格渲染。",
    },
)


def load_example() -> tuple:
    """返回 8 个 update：场景 + 6 个场景控件 + goal + auto_goal。"""
    choices, default_style = _style_choices()
    updates = scene_updates(SCENE_STYLE, choices, default_style)
    sample = Path(__file__).resolve().parent.parent / "assets" / "samples" / "style_sample_portrait.jpg"
    # goal 同步带上「风格化」场景的标签 / 提示语（场景是程序化改的，不会再触发切场景事件）
    goal_update = dict(updates[5])
    goal_update["value"] = EXAMPLE_GOAL
    return (
        gr.update(value=SCENE_STYLE),
        gr.update(value=str(sample), visible=True, label="① 上传原图（风格化）"),
        updates[1],
        updates[2],
        updates[3],
        updates[4],
        gr.update(**goal_update),
        gr.update(value=EXAMPLE_GOAL),
    )


COPILOT_SCENARIOS = {
    "style": SCENE_STYLE,
    "compose": SCENE_COMPOSE,
    "color": SCENE_COLOR,
    "meme": SCENE_MEME,
    "element": SCENE_ELEMENT,
}


def compose_goal_from_answers(kind: str, style: str, subject: str, default_style: str) -> dict:
    """三问 → {scenario, style, goal}；subject 为空时用“这张图”。"""
    key = str(kind or "").strip()
    scenario = COPILOT_SCENARIOS.get(key)
    if scenario is None:
        raise AgentUIError(f"不认识的起稿类型：{kind}")

    body = str(subject or "").strip() or "这张图"
    style_text = str(style or "").strip()
    if style_text not in _style_names():
        style_text = str(default_style or "").strip()

    if key == "style":
        goal = f"把{body}改成{style_text}风格，保留原有特征，画面干净"
    elif key == "compose":
        goal = f"把{body}合成到一张图里，{style_text}风格，主体清晰"
    elif key == "color":
        goal = f"把{body}做一次轻修：提亮一点、暗角轻一些"
        style_text = ""
    elif key == "meme":
        goal = f"做一张{body}的梗图，{style_text}风格，主角突出"
    else:
        goal = f"把{body}换成{style_text}画风，保留造型，背景干净"

    return {"scenario": scenario, "style": style_text, "goal": goal}


def _on_copilot(kind, style, subject, choices, default_style):
    try:
        data = compose_goal_from_answers(kind, style, subject, default_style)
    except AgentUIError as exc:
        raise gr.Error(str(exc)) from None

    updates = scene_updates(data["scenario"], choices, default_style)
    style_update = dict(updates[3])
    target_style = str(data.get("style") or "").strip()
    valid_values = {str(item[1]) for item in choices if isinstance(item, (tuple, list))}
    valid_values |= {str(item) for item in choices if isinstance(item, str)}
    if target_style and target_style in valid_values:
        style_update["value"] = target_style
    # 目标风格为空或不在候选里：不覆盖 value，沿用 scene_updates 的返回值
    goal_update = dict(updates[5])
    goal_update["value"] = data["goal"]
    return (
        gr.update(value=data["scenario"]),
        updates[0],
        updates[1],
        updates[2],
        style_update,
        updates[4],
        gr.update(**goal_update),
        data["goal"],  # auto_goal：三问起稿写进去的描述
    )


def _on_downgrade(session_id):  # noqa: ARG001 - 只为对齐 click 的输入，不重跑、不动 session
    """一键降级：只改控件（张数降为 1），不触发运行。"""
    return (
        gr.update(value=1),
        "已改成 1 张，请再点「生成计划」",
    )


def _attach_concept(
    brief: Brief,
    text: str,
    *,
    prev=None,
    mock: bool = False,
    chat_fn=None,
    subject=None,
    wants_meme=None,
    hotspot=None,
    issues=None,
) -> dict:
    """101 号：读图 → 定路线 → 写概念 → 自检/重写，一个入口管三件事。

    演练模式（mock）/ 调色场景直接 {}：一次网都不出。
    任何失败都静默返回 {}，绝不阻断出图。
    """
    scenario = str(getattr(brief, "scenario", "") or "")
    if mock or scenario == "color":
        return {}

    if subject is None and getattr(brief, "inputs", None):
        subject = scout.read_subject(brief.inputs[0], mock=False)
    subject = subject or None

    if wants_meme is None:
        wants_meme = bool(
            scenario == "meme"
            or any(word in str(text or "") for word in ideator.WANTS_MEME_WORDS)
        )

    if hotspot is None:
        candidate = getattr(brief, "hotspot", None) or None
        if isinstance(candidate, dict) and candidate and hotspot_mod.is_safe(candidate):
            hotspot = candidate

    goal_text = str(text or brief.goal or "")
    base_kwargs = dict(
        style=str(getattr(brief, "style", "") or ""),
        scenario=scenario or "style",
        has_image=bool(brief.inputs),
        subject=subject,
        hotspot=hotspot if isinstance(hotspot, dict) else None,
        wants_meme=bool(wants_meme),
        chat_fn=chat_fn,
    )
    try:
        concept = ideator.make_concept(
            goal_text,
            prev=prev or (brief.extra or {}).get("concept"),
            issues=issues,
            **base_kwargs,
        )
    except Exception:
        concept = {}

    if concept:
        # 概念自检：低于 3 分且指出了问题 → 带着问题重写一次（不再评第二次）
        try:
            score, issues_out = ideator.review_concept(
                concept,
                subject=subject,
                style=str(getattr(brief, "style", "") or ""),
                wants_meme=bool(wants_meme),
                chat_fn=chat_fn,
            )
        except Exception:
            score, issues_out = 5, []
        if int(score) < 3 and issues_out:
            try:
                rewritten = ideator.make_concept(
                    goal_text, prev=concept, issues=issues_out, **base_kwargs
                )
            except Exception:
                rewritten = {}
            concept = rewritten or concept

    if concept:
        extra = dict(brief.extra or {})
        extra["concept"] = concept
        brief.extra = extra
    return concept


# 101 号：swap 路线改走美感大片时，回复里先说明一句（永远给一版能直接做的）
SWAP_NOTE = "（想走梗的话，换一张有表情/有动作的图上传；这版先按「美感大片」给你排，更稳。）"


def _resolve_swap(brief: Brief, concept, text, *, mock: bool, subject=None):
    """route == "swap" → 不硬做梗：自动改走美感路线再要一个概念。

    返回 (最终概念, 说明文字)；说明只在该轮由 swap 触发时非空。
    拿不到美感概念时不挂概念，仍照常出计划（不死路）。
    """
    concept = dict(concept or {})
    if concept.get("route") != "swap":
        return concept, ""

    hint = str(concept.get("swap_hint") or ideator.DEFAULT_SWAP_HINT)
    note = f"{hint}\n{SWAP_NOTE}"
    aesthetic = {}
    if not mock:
        try:
            aesthetic = ideator.make_concept(
                str(text or brief.goal or ""),
                style=str(getattr(brief, "style", "") or ""),
                scenario=str(getattr(brief, "scenario", "") or "style"),
                prev=None,
                has_image=bool(brief.inputs),
                subject=subject or None,
                hotspot=None,
                wants_meme=False,
            )
        except Exception:
            aesthetic = {}

    if aesthetic and aesthetic.get("route") != "swap":
        extra = dict(brief.extra or {})
        extra["concept"] = aesthetic
        brief.extra = extra
        return aesthetic, note

    # 美感也拿不到：把 swap 概念摘掉，按 99 号兜底（无概念照样排计划）
    extra = dict(brief.extra or {})
    extra.pop("concept", None)
    brief.extra = extra
    return {}, note


def _route_label(route: str, meme_source: str = "") -> str:
    """计划卡路线徽标；swap 正常不会进计划卡，真遇到按美感兜底。"""
    if str(route) == "meme":
        if str(meme_source) == "hotspot":
            return "**路线**：反差梗 · 借用热梗"
        return "**路线**：反差梗 · 梗来自主体自身"
    return "**路线**：美感大片（不硬做梗）"


def _on_plan(
    scene,
    input_path,
    compose_paths,
    style,
    hard_labels,
    goal,
    extra,
    max_images,
    mock_flag,
    hotspot_id=None,
):
    try:
        if isinstance(compose_paths, str):
            compose_paths = [compose_paths]
        brief = build_brief_from_form(
            goal=goal,
            style=style,
            hard_labels=list(hard_labels or []),
            extra=extra,
            max_images=max_images,
            scenario=scene,
            input_path=input_path,
            input_paths=compose_paths,
            style_names=_style_names(),
            hotspot_id=hotspot_id,
        )
        # 99 号：点「生成计划」也先给一个创意概念（真实模式才调，失败不影响排计划）
        concept = _attach_concept(brief, str(goal or brief.goal), mock=bool(mock_flag))
        # 101 号：swap 路线不硬做梗，自动改走美感大片
        concept, swap_note = _resolve_swap(
            brief, concept, str(goal or brief.goal), mock=bool(mock_flag)
        )
        runtime = AgentRuntime(mock=bool(mock_flag))
        card = runtime.prepare(brief)
    except (AgentUIError, BriefError, PlannerError, moderation.ModerationError) as exc:
        raise gr.Error(str(exc)) from None

    session_id = uuid.uuid4().hex
    remember_runtime(session_id, runtime)
    plan_text = format_plan(card)
    if swap_note:
        plan_text = f"{swap_note}\n\n{plan_text}"
    return (
        session_id,
        plan_text,
        "计划已生成，点「开始创作」",
        [],
        None,
        None,
        "",
    )


def _on_run(session_id):
    runtime = runtime_for_session(session_id)
    if runtime is None:
        raise gr.Error("请先生成计划")
    try:
        summary = runtime.run()
    except Exception as exc:  # 运行时异常交给 UI 显示
        raise gr.Error(str(exc)) from None

    paths = gallery_paths(summary)
    final = summary.get("final") or None
    compare = summary.get("compare") or None
    failed = str(summary.get("status") or "") == "failed"
    return (
        format_summary(summary),
        gr.update(value=paths, visible=bool(paths)),
        gr.update(value=final, visible=bool(final)),
        gr.update(value=compare, visible=bool(compare)),
        format_meta(summary),
        gr.update(visible=failed),
    )


def _on_reset(session_id):
    _RUNTIMES.pop(str(session_id or ""), None)
    return (
        "",
        "",
        "",
        gr.update(value=[], visible=False),
        gr.update(value=None, visible=False),
        gr.update(value=None, visible=False),
        "",
    )


SCENARIO_TO_SCENE = {
    "style": SCENE_STYLE,
    "compose": SCENE_COMPOSE,
    "color": SCENE_COLOR,
    "meme": SCENE_MEME,
    "element": SCENE_ELEMENT,
}
HARD_VALUES = {value: label for label, value in HARD_OPTIONS.items()}


def _brief_from_intent(intent: director.Intent, image_path: str, *, mock: bool = False) -> Brief:
    """Intent → Brief（对话出图走这条，不经过表单）。"""
    kind = intent.scenario or "style"
    style = intent.style
    if kind in ("style", "element") and not style:
        names = _style_names()
        style = names[0] if names else ""
    # 106 号：自由创作可以没有参考图，别把 None 变成 "None" 字符串
    has_image = bool(str(image_path or "").strip())
    goal = intent.goal or ("按描述创作一张图" if kind == "create" else "把这张图做成作品")
    extra = {"raw": goal, "extra_text": goal, "compose_prompt": goal}
    concept = dict(getattr(intent, "concept", None) or {})
    if concept:
        extra["concept"] = concept
    # 121 号：语气轨（独立于 concept 存在，mock 下也能拿到）
    tone = str((concept or {}).get("tone") or "").strip().lower()
    if tone not in ideator.TONES:
        tone = ideator.detect_tone(goal)
    extra["tone"] = tone

    # 111 号：梗卡无条件算一次（单张 / 组图都吃），命中就挂进 extra
    # 123 号：梗图场景即使本地命中也要联网查一次新鲜细节（mock 永不出网）
    lore = researcher.research(goal, mock=bool(mock), force_web=(kind == "meme"))
    # 118 号：模型把 IP 原词洗掉时，用用户原话再检索一次（本地命中零网络）
    if not lore:
        raw_text = str(getattr(intent, "raw", "") or "").strip()
        if raw_text and raw_text != goal:
            lore = researcher.research(
                raw_text, mock=bool(mock), force_web=(kind == "meme")
            )
    if lore:
        extra["lore"] = lore

    # 118 号：梗图 + 命中梗卡时，概念以梗卡为准再问一次（真实模式多 1 次 chat；mock 返回 {}）
    if lore and kind == "meme":
        better = ideator.make_concept(
            goal,
            style=style,
            scenario=kind,
            has_image=has_image,
            wants_meme=True,
            lore=lore,
            tone=tone,
            mock=bool(mock),
        )
        if better:
            concept = dict(better)
            extra["concept"] = concept

    # 111 号：用户要字幕（或本身是梗图）时，从梗卡字幕里自动取第一条
    wants_text = any(
        word in goal for word in ("字幕", "配字", "文案", "标题", "加字", "配个字")
    ) or kind == "meme"
    caption = ""
    if lore and wants_text and "no_text" not in (intent.hards or ()):
        caps = [str(item).strip() for item in (lore.get("captions") or []) if str(item).strip()]
        caption = caps[0][:60] if caps else ""
    # 120 号：宣传图/海报/封面单张走海报大字，其余走底部字幕条
    caption_style = (
        "poster"
        if kind in ("create", "meme") and any(w in goal for w in ("宣传", "海报", "封面"))
        else "subtitle"
    )

    base_max = 1 if kind in ("compose", "color", "element", "create") else 2
    count = int(getattr(intent, "shots", 0) or 0)
    shots: list[dict] = []
    max_images = base_max
    aspect_value = str(getattr(intent, "aspect", "") or "") or detect_aspect(goal)
    # 110 号：用户要「一组/3 张」时，由套图导演写分镜（复用上面那份梗卡）
    if count >= 2 and kind in ("create", "meme", "style"):
        shots = series_director.make_shots(
            goal, count=count, concept=concept, lore=lore, mock=bool(mock), style=style
        )
        max_images = max(base_max, count)
        # 117 号：组图没指定画幅就整组默认 3:4（单张路径保持空串）
        if not aspect_value:
            aspect_value = series_director.SERIES_DEFAULT_ASPECT

    return Brief(
        goal=goal,
        scenario=kind,
        style=style,
        style_hint=style,
        mode="标准",
        hard_requirements=list(intent.hards),
        inputs=[str(image_path)] if has_image else [],
        max_images=max_images,
        aspect=aspect_value,
        shots=shots,
        caption=caption,
        caption_style=caption_style,
        wants_text=bool(wants_text),
        extra=extra,
    )


def _form_updates(intent: director.Intent):
    """Intent → 右侧「手动微调」4 个控件（场景/风格/硬要求/描述）。99 号：强度档位已去掉。"""
    scene = SCENARIO_TO_SCENE.get(intent.scenario)
    labels = [HARD_VALUES[value] for value in intent.hards if value in HARD_VALUES]
    return (
        gr.update(value=scene) if scene else gr.update(),
        gr.update(value=intent.style) if intent.style else gr.update(),
        gr.update(value=labels) if labels else gr.update(),
        gr.update(value=intent.goal) if intent.goal else gr.update(),
    )


NO_FORM = (gr.update(),) * 4


def _chat_history(history) -> list[dict]:
    return [dict(item) for item in (history or []) if isinstance(item, dict)]


# ----------------------------------------------------------------------
# A4-6：连续创作 —— 出图之后还能用嘴接着改
# ----------------------------------------------------------------------

GO_LABEL = "▶ 就按这个做"
GO_AGAIN_LABEL = "▶ 按这个重出"

# 「改什么」决定「拿哪张当参考图」：
# - 调色是确定性的像素运算（PIL），在成品上叠不会累积糊，所以参考图用上一张成品，可以连着调；
# - 风格/合成/梗图/元素都要过模型重绘，在成品上反复渲染会越描越糊，所以永远回原图。
COLOR_LABELS = {
    "temperature": "色温",
    "brightness": "亮度",
    "contrast": "对比",
    "saturation": "饱和度",
    "sharpness": "锐化",
    "vignette": "暗角",
}
COLOR_FALSE_FRIENDS = ("特别", "区别", "类别", "分别", "告别", "个别")
# 顺序有意义：先认「暗角」，别让「暗」把亮度规则抢走
_COLOR_DELTA_RULES = (
    ("temperature", ("偏暖", "暖"), 15),
    ("temperature", ("偏冷", "蓝调", "冷"), -15),
    ("vignette", ("暗角", "氛围"), 20),
    ("brightness", ("提亮", "亮"), 12),
    ("brightness", ("压暗", "暗"), -12),
    ("contrast", ("通透", "对比"), 10),
    ("saturation", ("低饱和", "降饱和", "淡", "灰"), -12),
    ("saturation", ("高饱和", "鲜艳", "饱和"), 12),
    ("sharpness", ("锐", "清晰"), 10),
)
TWEAK_STYLE_VERBS = ("换成", "改成", "换个", "换一种", "换一下", "改用")
# 99 号：「换个创意 / 换个方向」= 风格不变，让创意总监重想一个概念
TWEAK_CONCEPT_WORDS = ("换个创意", "换个方向", "换个点子", "换个梗", "重想一个", "换一个创意", "换个思路")
CREATE_WORDS = ("画", "做", "生成", "来一张", "弄一张")

# 99 号：用户明确松绑时，才把上一轮继承下来的硬要求去掉（「可以加字了」「构图随便改」）
RELAX_HARD_WORDS = (
    ("no_text", ("加字", "加点字", "加文字", "带点字", "加标题")),
    ("no_face_change", ("可以改脸", "换脸也行", "改脸也可以")),
    ("keep_composition", ("可以改构图", "构图随便", "改构图也行")),
)

# 出图后的最后一句：按场景给 2–3 个真能走的下一步（不复述参数）
NEXT_STEPS = {
    "style": "做好了这个风格不满意？可以直接说「再暖一点」「换成赛博朋克」「换个创意」，我接着改。",
    "color": "调好了。还想动就说「再亮一点」「饱和度低一些」，我在这张上继续。",
    "meme": "做好了。想换梗或换文字直接说，我重排一版。",
    "compose": "做好了。想换主角、换场景直接说，我重排一版。",
    "element": "做好了。想换元素风格直接说，我在这张上继续。",
}

# 113 号：组图跑完后给「改第 N 张」的用法
SERIES_NEXT_STEP = (
    "组图做好了。想改哪一张，直接跟我说：\n"
    "· 「第 2 张字幕改成「……」」——只重叠这张的字幕，不重新出图、不花钱。"
)

# 98 号：没过评审时给的重试方向（只说真能走的路：「换成水彩」「换个创意」都会被 _tweak_intent 接住）
FAILED_NEXT = {
    "style": "想再试一版可以说「换个创意」或「换成水彩」，我按这张原图重新排计划。",
    "color": "想换个调法可以说「亮一点」「对比强一点」，我在原图上重排一次。",
    "meme": "想再试可以说「换个创意」或换个说法，我重排一版。",
    "compose": "想再试可以换一张参考图再说一次，我重排一版。",
    "element": "想再试可以说「换个创意」，我在这张原图上重排计划。",
}


def _color_deltas(text: str) -> dict:
    """把「再暖一点 / 亮一点，别太黄」翻成整数增量；没认出任何一项就返回空。"""
    remaining = str(text or "")
    deltas: dict[str, int] = {}

    for key, words, value in _COLOR_DELTA_RULES:
        if key in deltas:
            continue
        for word in words:
            if word not in remaining:
                continue
            idx = remaining.find(word)
            # 只看同一分句内的否定（「别太黄」「不要那么亮」），命中就跳过这一次出现
            clause = re.split(r"[，,。；;：:！!？?\s]", remaining[:idx])[-1]
            for friend in COLOR_FALSE_FRIENDS:
                clause = clause.replace(friend, "")
            remaining = remaining.replace(word, " ", 1)
            if any(neg in clause for neg in ("不", "别", "勿", "没")):
                continue
            deltas[key] = value
            break

    if "黄" in remaining:
        # 「别太黄」= 往冷里拉一点，不动其他参数
        deltas["temperature"] = deltas.get("temperature", 0) - 6
    return deltas


def _merge_hards(prev_hards, raw: str) -> tuple[str, ...]:
    """99 号拍板：接话改默认继承上一轮的硬要求；本句新提到的追加；明确松绑的才去掉。"""
    kept: list[str] = []
    for item in prev_hards or []:
        text = str(item or "").strip()
        if text in HARD_VALUES and text not in kept:
            kept.append(text)
    for value in director.detect_hards(raw):
        if value not in kept:
            kept.append(value)
    for value, words in RELAX_HARD_WORDS:
        for word in words:
            idx = raw.find(word)
            if idx < 0:
                continue
            # 前面带着「不/别/勿/没」的是在强调要求（「不加字」），不是松绑
            if any(neg in raw[max(0, idx - 3):idx] for neg in ("不", "别", "勿", "没")):
                continue
            if value in kept:
                kept.remove(value)
            break
    return tuple(kept)


def _tweak_intent(text: str, prev: dict):
    """短句接话识别：换风格 / 换个创意 / 调色；拿不准返回 None（交给 create/ask）。

    演练模式不出网，director 的规则表里没有 tweak，这里补一层纯规则识别。
    99 号：去掉「彻底一点 / 轻量一点」的档位切换（档位已取消）；接话改默认继承上一轮硬要求。
    """
    raw = str(text or "").strip()
    if not raw or len(raw) > 30:
        return None
    # 98 号：带问号/疑问词的是提问（「换成水彩和换成油画有什么区别？」），不是接话改
    if any(hint in raw for hint in director.QUESTION_HINTS):
        return None

    data = prev if isinstance(prev, dict) else {}
    prev_intent = dict(data.get("intent") or {})
    # state 顶层记着「上一版实际开工用的风格」：调色那轮 intent 里没有风格，
    # 光看 intent 会丢掉「水彩」，后续「换成赛博朋克」就写不出 水彩 → 赛博朋克
    prev_style = str(data.get("style") or prev_intent.get("style") or "")
    prev_hards = data.get("hards") or prev_intent.get("hards") or []
    hards = _merge_hards(prev_hards, raw)

    # 换风格：必须有「换成/改成/换个」这类动词 + 一个真实存在的风格名
    new_style = director.detect_style(raw)
    if new_style and any(word in raw for word in TWEAK_STYLE_VERBS):
        return director.Intent(
            action="tweak",
            scenario="style",
            style=new_style,
            hards=hards,
            goal=raw,
        )

    # 换个创意：风格不变，只让创意总监重想一个概念
    if prev_style and any(word in raw for word in TWEAK_CONCEPT_WORDS):
        return director.Intent(
            action="tweak",
            scenario="style",
            style=prev_style,
            hards=hards,
            goal=raw,
        )

    # 调色：带具体调节词才算；「来一张暖色的」这种新建需求不抢
    if _color_deltas(raw) and not any(word in raw for word in CREATE_WORDS):
        return director.Intent(
            action="tweak",
            scenario="color",
            goal=raw,
        )
    return None


def _tweak_color_card(runtime: AgentRuntime, brief: Brief, deltas: dict) -> dict:
    """调色：按连续改算出的细调数值排计划。

    不改 planner：它的规则是整档 ±25/±20，接不上「+15」这种一句一调的细活。
    这里复用同一套 color.adjust 参数契约，自己组 3 步计划（调色 → 检查 → 保存）。
    """
    params = {key: 0 for key in COLOR_LABELS}
    params.update(deltas)
    detail = "｜".join(
        f"{COLOR_LABELS[key]} {value:+d}" for key, value in deltas.items()
    )
    plan_obj = Plan(
        steps=[
            Step(
                id="color",
                kind="color.adjust",
                title=f"调色「{brief.goal[:20]}」",
                detail=detail,
                params={"inputs": list(brief.inputs), "params": params},
            ),
            Step(
                id="critic",
                kind="critic",
                title="检查硬要求",
                detail="常规检查",
                params={"hard_requirements": []},
            ),
            Step(
                id="deliver",
                kind="deliver",
                title="保存成品",
                detail="写入 outputs/",
                params={"output_dir": "outputs"},
            ),
        ]
    )
    return runtime.prepare(brief, plan=plan_obj)


def _tweak_no_prev(say: str, past: list[dict], user_bubble: dict, snapshot: dict, intent):
    """还没出过图：只把改后的参数回填表单，不排计划。"""
    past = past + [user_bubble, {"role": "assistant", "content": say}]
    return (
        past,
        "",
        gr.update(visible=False),
        gr.update(visible=True),
        {"intent": snapshot},
        gr.update(visible=False),
    ) + _form_updates(intent)


# 98 号：打字确认（不点按钮，说一句也算数）——只认短句，带问号/疑问词的交给问答
CONFIRM_WORDS = (
    "就按这个做", "按这个做", "就按这个", "按这个来", "就这么做", "就这么办",
    "开始吧", "开始", "开跑", "确认", "可以", "好的", "没问题", "做吧", "出图吧", "出图",
)
CONFIRM_MAX_CHARS = 12
CONFIRM_GO_REPLY = "好，就按这个计划开跑，出完图我直接把成品贴在这里。"
NO_PLAN_REPLY = "现在还没有待确认的计划——先说一句你想怎么改这张图，我排好计划你再确认。"
ASK_FOR_IMAGE_TWEAK = "先给我一张图吧——点输入框左边的 📎 上传一张，我收到图就按你说的改。"
MODERATION_REPLY = "{exc}。换个方向或换种说法，我再帮你排计划。"


def _tweak_has_context(state: dict, chat_image_path) -> bool:
    """有没有能接话的上下文：待确认计划 / 上一张成品 / 原图 / 上一版风格 / 刚传的图。"""
    data = dict(state or {})
    return bool(
        data.get("session")
        or data.get("result")
        or data.get("image")
        or data.get("style")
        or chat_image_path
    )


def _tweak_reply(text: str, tweaked, prev: dict, chat_image_path, mock_flag, past, user_bubble):
    """连续改：有原图/上一张成品就直接排新计划（没出过图也能接着改主意）。"""
    data = dict(prev or {})
    snapshot = tweaked.to_dict()
    prev_intent = dict(data.get("intent") or {})
    prev_style = str(data.get("style") or prev_intent.get("style") or "")
    prev_hards = list(data.get("hards") or prev_intent.get("hards") or [])
    prev_concept = dict(data.get("concept") or prev_intent.get("concept") or {})
    prev_result = str(data.get("result") or "")
    prev_image = str(data.get("image") or "") or str(chat_image_path or "")

    has_result = bool(prev_result) and Path(prev_result).is_file()
    has_image = bool(prev_image) and Path(prev_image).is_file()
    # 调色用成品（可叠）；其余场景用原图（防糊）。还没出过成品时，调色就落在原图上。
    scenario = tweaked.scenario or "style"
    use_result = scenario == "color"
    on_result = use_result and has_result
    base = prev_result if on_result else prev_image
    has_base = on_result or has_image

    if not has_base:
        if has_result:
            say = "原图找不到了，我先按你说的把参数改好；重新上传原图再点「生成计划」就能接着做。"
        else:
            say = tweaked.say or "已按你说的改好参数，点「⚙」里的「生成计划」就能接着做。"
        return _tweak_no_prev(say, past, user_bubble, snapshot, tweaked)

    deltas = _color_deltas(text) if use_result else {}
    if use_result and not deltas:
        deltas = {"temperature": 10, "contrast": 5}
    concept: dict = {}
    swap_note = ""

    try:
        brief = _brief_from_intent(tweaked, base or "", mock=bool(mock_flag))
        if not use_result:
            # 先过敏感词，再找创意总监要概念（真实模式才调，失败不影响排计划）
            moderation.check_brief(brief)
            concept = _attach_concept(brief, text, prev=prev_concept, mock=bool(mock_flag))
            # 101 号：swap → 改走美感大片，说明拼在回复最前面
            concept, swap_note = _resolve_swap(brief, concept, text, mock=bool(mock_flag))
        runtime = AgentRuntime(mock=bool(mock_flag))
        card = (
            _tweak_color_card(runtime, brief, deltas)
            if use_result
            else runtime.prepare(brief)
        )
    except moderation.ModerationError as exc:
        past += [
            user_bubble,
            {"role": "assistant", "content": f"{exc}。换个方向或换种说法，我再帮你排计划。"},
        ]
        return (
            past,
            "",
            gr.update(),
            gr.update(),
            dict(prev or {}),
            gr.update(visible=False),
        ) + NO_FORM
    except (AgentUIError, BriefError, PlannerError) as exc:
        past += [
            user_bubble,
            {
                "role": "assistant",
                "content": f"这句我还差点信息：{exc}\n换个说法，或者点右上角 ⚙ 直接在参数里填也行。",
            },
        ]
        return (
            past,
            "",
            gr.update(visible=False),
            gr.update(visible=False),
            {},
            gr.update(visible=False),
        ) + NO_FORM

    session_id = uuid.uuid4().hex
    remember_runtime(session_id, runtime)
    plan_text = format_plan(card)
    cost = float((card.get("estimate") or {}).get("cost_cny") or 0.0)

    if use_result:
        detail = "、".join(
            f"{COLOR_LABELS[key]} {value:+d}" for key, value in deltas.items()
        )
        where = (
            "叠在上一张成品上（调色是确定性的，可以连着叠）"
            if on_result
            else "在你这张原图上调（调色是确定性的）"
        )
        explain = f"{detail}，{where}，本地处理不花钱。"
    else:
        moves = []
        if brief.style and brief.style != prev_style:
            moves.append(f"风格从 {prev_style or '上一版'} → {brief.style}")
        prev_title = str(prev_concept.get("title") or "")
        new_title = str((concept or {}).get("title") or "")
        if brief.style == prev_style and new_title and new_title != prev_title:
            moves.append(
                f"换个创意：《{prev_title}》→《{new_title}》"
                if prev_title
                else f"换个创意：《{new_title}》"
            )
        # 出过成品：回原图重绘（成品上反复风格化会糊）；还没出图（改主意）：就在这张原图上做
        base_note = (
            "用原图重新渲染（在成品上反复风格化会糊）"
            if has_result
            else "用你这张原图渲染"
        )
        explain = (
            f"{'；'.join(moves) or '按你说的再出一版'}；"
            f"{base_note}，预算 ¥{cost:.2f}。"
        )
    if swap_note:
        explain = f"{swap_note}\n{explain}"

    past = past + [
        user_bubble,
        {
            "role": "assistant",
            "content": (
                f"{explain}\n\n我打算这么干：\n\n"
                f"{render_plan_card(card) or _esc(plan_text).replace(chr(10), '<br/>')}"
                "\n\n确认就点下面的按钮。"
            ),
        },
    ]
    state = {
        "intent": snapshot,
        "session": session_id,
        # 原图始终保留：下一轮换风格还要回原图
        "image": prev_image,
        "plan": plan_text,
        # 上一张成品：下一轮调色继续往上叠；还没出过图就留空
        "result": prev_result if has_result else "",
        # 上一版实际开工的风格/硬要求/创意：调色轮 intent 里没有这些，靠 state 续上
        "style": brief.style or prev_style,
        "hards": prev_hards if use_result else list(brief.hard_requirements),
        "concept": concept or prev_concept,
    }
    return (
        past,
        "",
        gr.update(visible=True, value=GO_AGAIN_LABEL if has_result else GO_LABEL),
        gr.update(visible=False),
        state,
        gr.update(visible=False),
    ) + _form_updates(tweaked)


def _confirm_intent(text: str) -> bool:
    """打字确认：从 98 号真实对话验收里补的一层——不想点按钮，说「就按这个做」「开始吧」也算数。"""
    raw = str(text or "").strip().strip("。！!～~,.， ")
    if not raw or len(raw) > CONFIRM_MAX_CHARS:
        return False
    if any(hint in raw for hint in director.QUESTION_HINTS):
        return False
    return any(word in raw for word in CONFIRM_WORDS)


SHOT_EDIT_NONE_REPLY = (
    "现在手上没有一组图可以改。先做一组图（比如「来一组 3 张…」），"
    "再跟我说「第 2 张字幕改成…」。"
)


def _shot_edit_reply(
    edit: dict, state: dict, past: list, user_bubble: dict, mock_flag: bool = False
):
    """113 号：组图「改第 N 张字幕」——本地 PIL 重叠，立即生效，不重新出图不花钱。

    114 号：`redraw` 改成「只重画那一张」——先排单张计划（要用户点确认），
    确认后由 `_on_go` 覆盖回 `finals[N-1]`。
    """
    shots = [dict(row) for row in (state.get("shots") or []) if isinstance(row, dict)]
    finals = [str(p) for p in (state.get("finals") or [])]
    index = int(edit.get("index") or 0)
    has_plan = bool(state.get("session"))
    has_result = bool((state.get("result") or "")) and not has_plan

    def _stay(say: str):
        return (
            past + [user_bubble, {"role": "assistant", "content": say}],
            "",
            gr.update(visible=has_plan),
            gr.update(visible=has_result),
            state,
            gr.update(visible=False),
        ) + NO_FORM

    if len(shots) < 2 or not finals:
        return _stay(SHOT_EDIT_NONE_REPLY)
    if not (1 <= index <= len(shots)):
        return _stay(f"这组只有 {len(shots)} 张：第 1~{len(shots)} 张，改哪一张？")

    if edit.get("action") == "redraw":
        snapshot = dict(state.get("intent") or {})
        shot = shots[index - 1]
        base_visual = str(shot.get("visual") or "").strip()
        extra_tweak = str(edit.get("value") or "").strip()
        base_goal = str(snapshot.get("goal") or "").strip() or "按描述创作"
        intent = director.Intent(
            action="create",
            scenario=str(snapshot.get("scenario") or "create"),
            style=str(state.get("style") or snapshot.get("style") or ""),
            aspect=str(snapshot.get("aspect") or ""),
            mode="标准",
            hards=tuple(state.get("hards") or snapshot.get("hards") or ()),
            goal=base_goal,
            concept={},  # 组图概念不套到单张（本张 visual 更具体）
        )
        try:
            brief = _brief_from_intent(
                intent, str(state.get("image") or ""), mock=bool(mock_flag)
            )
            redraw_goal = f"{base_goal}；只重画第 {index} 张：{base_visual}" + (
                f"；{extra_tweak}" if extra_tweak else ""
            )
            brief.goal = redraw_goal
            brief.shots = []
            brief.max_images = 1
            brief.caption = str(shot.get("caption") or "")
            brief.caption_style = str(shot.get("caption_style") or "subtitle")
            brief.wants_text = bool(brief.caption)
            brief.extra = dict(brief.extra or {})
            brief.extra.pop("concept", None)
            brief.extra["raw"] = redraw_goal
            brief.extra["extra_text"] = redraw_goal
            brief.extra["compose_prompt"] = redraw_goal
            if state.get("lore"):
                brief.extra["lore"] = dict(state.get("lore") or {})
            moderation.check_brief(brief)
            runtime = AgentRuntime(mock=bool(mock_flag))
            card = runtime.prepare(brief)
        except moderation.ModerationError as exc:
            return _stay(MODERATION_REPLY.format(exc=exc))
        except (AgentUIError, BriefError, PlannerError) as exc:
            return _stay(f"重画这步还差点信息：{exc}")

        session_id = uuid.uuid4().hex
        remember_runtime(session_id, runtime)
        plan_text = format_plan(card)
        left = max(0, len(shots) - 1)
        reply = past + [
            user_bubble,
            {
                "role": "assistant",
                "content": (
                    f"只重画第 {index} 张（其他 {left} 张不动）——我打算这么干：\n\n"
                    f"{render_plan_card(card) or _esc(plan_text).replace(chr(10), '<br/>')}"
                    "\n\n确认就点下面的按钮。"
                ),
            },
        ]
        new_state = dict(state)
        new_state.update(
            {
                "intent": intent.to_dict(),
                "session": session_id,
                "plan": plan_text,
                "style": brief.style,
                "hards": list(brief.hard_requirements),
                "concept": {},
                "replace_shot": index,
            }
        )
        return (
            reply,
            "",
            gr.update(visible=True, value=GO_LABEL),
            gr.update(visible=False),
            new_state,
            gr.update(visible=False),
        ) + NO_FORM

    value = str(edit.get("value") or "").strip()[:60]
    if not value:
        return _stay(f"第 {index} 张的字幕要改成什么？直接说：第 {index} 张字幕改成「……」")

    target = shots[index - 1]
    final_path = finals[index - 1] if index - 1 < len(finals) else ""
    raw = str(target.get("raw") or "") or str(target.get("image") or "")
    if not (final_path and raw and Path(raw).is_file()):
        return _stay(f"第 {index} 张的底图找不到了，改不了字幕；重新出一组吧。")

    try:
        from PIL import Image as _Image

        from modules import caption as caption_mod

        img = _Image.open(raw).convert("RGB")
        out = caption_mod.draw_caption(
            img, value, style=str(target.get("caption_style") or "subtitle")
        )
        out.convert("RGB").save(final_path, quality=95)
    except Exception as exc:
        return _stay(f"改字幕没成：{exc}")

    target["caption"] = value
    target["image"] = final_path
    shots[index - 1] = target
    new_state = dict(state)
    new_state["shots"] = shots
    reply = past + [
        user_bubble,
        {
            "role": "assistant",
            "content": f"第 {index} 张的字幕改成「{value}」了（本地叠字，不重新出图、不花钱）。",
        },
        {"role": "assistant", "content": [{"type": "image", "path": final_path}]},
    ]
    return (
        reply,
        "",
        gr.update(visible=False),
        gr.update(visible=False),
        new_state,
        gr.update(visible=False),
    ) + NO_FORM


# ===== 138 号：联网找图（候选 → 点名入库）=====
COLLECT_MOCK_REPLY = (
    "演练模式不联网——切真实模式（顶栏 ○ 演练模式 点一下）我再帮你找；"
    "也可以自己来：🛠 手动调试 → 🎭 元素角色库 → 🌐 联网找图。"
)
COLLECT_EMPTY_REPLY = (
    "没搜到候选：换个关键词再试试，或者稍后再来（Bing 图片页可能限流）。"
    "也可以 🛠 手动调试 → 🎭 元素角色库 → 🌐 联网找图 自己搜。"
)


def _collect_reply(past, state):
    """找图类分支的统一返回形状（照 ask 分支：不动表单、聊天按钮保持现状）。"""
    return (past, "", gr.update(), gr.update(), state, gr.update(visible=False)) + NO_FORM


def _collect_pick_reply(pick, collect_state, state, past, user_bubble):
    """用户点名第几张 → 写库 → 回执；回完把候选清掉。"""
    state = dict(state)
    state.pop("collect", None)
    if pick.get("error"):
        past += [user_bubble, {"role": "assistant", "content": str(pick["error"])}]
        return _collect_reply(past, state)
    items = list(collect_state.get("items") or [])
    indices = [i for i in (pick.get("indices") or []) if isinstance(i, int)]
    name = str(pick.get("name") or "").strip() or str(collect_state.get("name") or "").strip()
    kind = pick.get("kind") or collect_state.get("kind") or "角色"
    saved, fails = collect.save_picked(
        items, indices, name, kind, query=str(collect_state.get("query") or "")
    )
    if saved and str(kind) == "角色":
        source = ""
        try:
            source = str(items[indices[0]].get("purl") or "")
        except Exception:
            source = ""
        lines = [
            f"✅ 已存为角色「{saved[0]}」——🛠 手动调试 → 创作工坊「主角」下拉能选"
            f"（同名会覆盖旧图）；来源：{source or '网络'}"
        ]
    elif saved:
        lines = [
            "✅ 已导入元素「" + "」「".join(saved) + "」（来源已记录）：侧栏 🎭 元素角色库 里能看"
        ]
    else:
        lines = ["⚠️ 没存进去："]
    lines.extend(fails or [])
    past += [user_bubble, {"role": "assistant", "content": "\n".join(lines)}]
    return _collect_reply(past, state)


def _collect_request_reply(request, state, past, user_bubble, mock_flag):
    """找图请求：演练模式不出网；真实模式联网找候选，贴图 + 话术（默认不入库）。"""
    query = str(request.get("query") or "").strip()
    if mock_flag:
        past += [user_bubble, {"role": "assistant", "content": COLLECT_MOCK_REPLY}]
        return _collect_reply(past, dict(state))
    items = collect.collect_for(query, limit=6)
    if not items:
        past += [user_bubble, {"role": "assistant", "content": COLLECT_EMPTY_REPLY}]
        return _collect_reply(past, dict(state))
    content = [{"type": "text", "text": collect.candidates_text(query, items)}]
    content += [{"type": "image", "path": str(item.get("path"))} for item in items]
    past += [user_bubble, {"role": "assistant", "content": content}]
    new_state = dict(state)
    new_state["collect"] = {
        "items": items,
        "query": query,
        "name": str(request.get("name") or ""),
        "kind": str(request.get("kind") or "角色"),
    }
    return _collect_reply(past, new_state)


def _on_chat(message, history, scene, mock_flag, chat_image_path=None, pending=None):
    """对话区入口（v83-2）：在原有 10 个输出后面追加左栏「细节调试」清单。"""
    out = _on_chat_core(message, history, scene, mock_flag, chat_image_path, pending)
    out = tuple(out)
    # 第 5 个输出（下标 4）是 chat_state，清单始终跟着它走
    return out + (render_tune_box(out[4] if len(out) > 4 else {}),)


def _on_chat_core(message, history, scene, mock_flag, chat_image_path=None, pending=None):
    """对话区：解析意图 → 决定回话/出计划/回填表单（A4-2 六分支）。

    返回 10 个值：chatbot, chat_in, chat_go, chat_tune, chat_state, chat_empty,
    scenario_radio, style_dropdown, hard_group, goal_box。（99 号去掉了 mode_radio）
    mock 勾着就只走规则、不出网；create 有图时只排计划，点确认才出图。
    """
    text = str(message or "").strip()
    past = _chat_history(history)
    state = dict(pending or {})
    if not text:
        return (past, "", gr.update(), gr.update(), state, gr.update()) + NO_FORM

    user_bubble = {"role": "user", "content": _esc(text)}
    has_plan = bool(state.get("session"))
    has_result = bool(state.get("result")) and not has_plan

    # ⓪ 打字确认：计划挂着时说「就按这个做 / 开始吧 / 确认」= 点确认按钮（_on_confirm 接着跑）
    if _confirm_intent(text):
        if has_plan:
            past += [user_bubble, {"role": "assistant", "content": CONFIRM_GO_REPLY}]
            confirm_state = dict(state)
            confirm_state["_confirm"] = True
            return (
                past,
                "",
                gr.update(visible=True, value=GO_LABEL),
                gr.update(visible=False),
                confirm_state,
                gr.update(visible=False),
            ) + NO_FORM
        past += [user_bubble, {"role": "assistant", "content": NO_PLAN_REPLY}]
        return (
            past,
            "",
            gr.update(visible=False),
            gr.update(visible=has_result),
            state,
            gr.update(visible=False),
        ) + NO_FORM

    # 113 号：组图改第 N 张（本版：改字幕，本地重叠立即生效）
    shot_edit = series_director.parse_shot_edit(text)
    if shot_edit is not None:
        return _shot_edit_reply(shot_edit, state, past, user_bubble, mock_flag)

    # 138 号：联网找图 —— 先给候选（默认不入库），用户点名「第 N 张，存为 XX」才写库
    collect_state = state.get("collect")
    if isinstance(collect_state, dict) and collect_state.get("items"):
        pick = collect.parse_collect_pick(text, len(collect_state["items"]))
        if pick is not None:
            return _collect_pick_reply(pick, collect_state, state, past, user_bubble)
    request = collect.parse_collect_request(text)
    if request is not None:
        return _collect_request_reply(request, state, past, user_bubble, mock_flag)

    # A4-6：短句接话（「再暖一点」「换成赛博朋克」「换个创意」）→ 连续创作
    # 98 号：还没有任何上下文（没图、没计划、没成品）时先要图，别回「参数改好了」
    tweaked = _tweak_intent(text, state)
    if tweaked is not None:
        if not _tweak_has_context(state, chat_image_path):
            past += [user_bubble, {"role": "assistant", "content": ASK_FOR_IMAGE_TWEAK}]
            return (
                past,
                "",
                gr.update(visible=False),
                gr.update(visible=False),
                state,
                gr.update(visible=False),
            ) + NO_FORM
        return _tweak_reply(
            text, tweaked, state, chat_image_path, mock_flag, past, user_bubble
        )

    intent = director.parse_intent(
        text, past, has_input=bool(chat_image_path), mock=bool(mock_flag)
    )
    snapshot = intent.to_dict()

    # ① 只问功能：回一句话，不动表单、不执行；挂着的计划原样保留（插问一句不该把计划弄丢）
    if intent.action == "ask":
        answer = chat_mod.reply(text, past, scene=str(scene or ""), mock=bool(mock_flag))
        past += [user_bubble, {"role": "assistant", "content": answer}]
        return (
            past,
            "",
            gr.update(visible=has_plan),
            gr.update(visible=has_result),
            state,
            gr.update(visible=False),
        ) + NO_FORM

    # ② create 但缺参考图：先要图，不排计划
    if intent.action == "create" and intent.missing:
        say = intent.say or director.SAY_NEED_IMAGE
        past += [
            user_bubble,
            {
                "role": "assistant",
                "content": say + "\n\n（点输入框左边的 📎 选一张参考图，再发一次就行。）",
            },
        ]
        return (
            past,
            "",
            gr.update(visible=False),
            gr.update(visible=False),
            {"intent": snapshot},
            gr.update(visible=False),
        ) + NO_FORM

    # ③ create 且有图：直接出计划，等确认
    if intent.action == "create":
        try:
            brief = _brief_from_intent(intent, chat_image_path or "", mock=bool(mock_flag))
            # 先过敏感词（在花钱找创意之前）；创意没随意图带出来时，让创意总监单独补一个
            moderation.check_brief(brief)
            concept = dict((brief.extra or {}).get("concept") or {})
            if not concept:
                concept = _attach_concept(brief, text, mock=bool(mock_flag))
            # 101 号：swap → 不硬做梗，自动改走美感大片再要一个概念
            concept, swap_note = _resolve_swap(brief, concept, text, mock=bool(mock_flag))
            if concept:
                snapshot = dict(snapshot)
                snapshot["concept"] = concept
            runtime = AgentRuntime(mock=bool(mock_flag))
            card = runtime.prepare(brief)
        except moderation.ModerationError as exc:
            # 98 号：敏感描述单独回一句，别混进「差点信息」里、也别引导去 ⚙ 绕过
            past += [
                user_bubble,
                {"role": "assistant", "content": MODERATION_REPLY.format(exc=exc)},
            ]
            return (
                past,
                "",
                gr.update(visible=has_plan),
                gr.update(visible=has_result),
                state,
                gr.update(visible=False),
            ) + NO_FORM
        except (AgentUIError, BriefError, PlannerError) as exc:
            past += [
                user_bubble,
                {
                    "role": "assistant",
                    "content": f"这句我还差点信息：{exc}\n换个说法，或者点右上角 ⚙ 直接在参数里填也行。",
                },
            ]
            return (
                past,
                "",
                gr.update(visible=False),
                gr.update(visible=False),
                {},
                gr.update(visible=False),
            ) + NO_FORM

        session_id = uuid.uuid4().hex
        remember_runtime(session_id, runtime)
        plan_text = format_plan(card)
        # 126 号：bubble 里放结构化卡片；渲染失败回退 Markdown 计划
        card_html = render_plan_card(card) or _esc(plan_text).replace("\n", "<br/>")
        prefix = f"{swap_note}\n\n" if swap_note else ""
        past += [
            user_bubble,
            {
                "role": "assistant",
                "content": f"{prefix}我打算这么干：\n\n{card_html}\n\n确认就点下面的按钮。",
            },
        ]
        state = {
            "intent": snapshot,
            "session": session_id,
            "image": str(chat_image_path or ""),
            "plan": plan_text,
            # A4-6：记住这一版的风格/硬要求/创意，连续改时用来写「水彩 → 赛博朋克」并继承限制
            "style": intent.style,
            "hards": list(brief.hard_requirements),
            "concept": dict((brief.extra or {}).get("concept") or {}),
        }
        return (
            past,
            "",
            gr.update(visible=True, value=GO_LABEL),
            gr.update(visible=False),
            state,
            gr.update(visible=False),
        ) + _form_updates(intent)

    # ④ tweak：非演练模式下 LLM 直接判成 tweak 的，走同一条连续改路径
    return _tweak_reply(
        text, intent, state, chat_image_path, mock_flag, past, user_bubble
    )


def _on_go(history, pending):
    """点「▶ 就按这个做 / ▶ 按这个重出」：跑完整个闭环，成品直接进气泡。

    98 号：评审没过 ≠ 成品——失败时只贴一张「未过评审的尝试图」并给重试建议，
    不写 result（不记进创作记忆），也不再夸「做好了」。
    """
    past = _chat_history(history)
    state = dict(pending or {})
    # A4-6：按钮文案一跑完就复原，别让「重出」串到下一轮
    back_to_first = gr.update(visible=False, value=GO_LABEL)
    runtime = runtime_for_session(str(state.get("session") or ""))
    if runtime is None:
        past.append({"role": "assistant", "content": "计划已过期，再说一次需求就行。"})
        return past, back_to_first, gr.update(visible=False), state

    try:
        summary = runtime.run()
    except Exception as exc:  # 运行异常交给对话显示，不抛到 Gradio
        past.append({"role": "assistant", "content": f"这次没做成：{exc}"})
        return past, back_to_first, gr.update(visible=False), state

    done = str(summary.get("status") or "") == "done"
    attempts = summary.get("attempts") or []
    image = str(attempts[-1].get("image") or "") if attempts else ""
    image = image or str(summary.get("final") or "")
    # 113 号：组图整组成品（单张时就是 [final]）
    finals = [
        str(p) for p in (summary.get("finals") or []) if str(p) and Path(str(p)).is_file()
    ]
    scenario = str((state.get("intent") or {}).get("scenario") or "style")
    past.append({"role": "assistant", "content": format_summary(summary)})

    # 114 号：重画第 N 张——把这次单张成品覆盖回组图里那一张，其它张不动
    replace_index = int(state.get("replace_shot") or 0)
    replaced = 0
    replaced_path = ""
    if (
        done
        and replace_index
        and 1 <= replace_index <= len(state.get("finals") or [])
        and (state.get("shots") or [])
    ):
        try:
            from PIL import Image as _Image

            src = str(summary.get("final") or image)
            target_final = str((state.get("finals") or [])[replace_index - 1])
            if not (src and Path(src).is_file() and target_final):
                raise RuntimeError("没拿到重画后的成品")
            _Image.open(src).convert("RGB").save(target_final, quality=95)
            # 临时成品（outputs/agent_<新run>_<风格>.jpg）别留在作品库里
            try:
                src_parent = Path(src).resolve().parent
                out_dir = Path(runtime.outputs_dir).resolve()
                if (
                    Path(src).resolve() != Path(target_final).resolve()
                    and src_parent in (out_dir, out_dir / "_mock")
                ):
                    Path(src).unlink()
            except Exception:
                pass
            rows = [dict(r) for r in (state.get("shots") or []) if isinstance(r, dict)]
            row = dict(rows[replace_index - 1])
            raw_new = str(attempts[-1].get("image") or "") if attempts else ""
            row["image"] = target_final
            row["raw"] = raw_new if raw_new and Path(raw_new).is_file() else target_final
            if attempts:
                row["passed"] = bool(attempts[-1].get("passed"))
                row["score"] = attempts[-1].get("score")
            rows[replace_index - 1] = row
            state = dict(state)
            state["shots"] = rows
            replaced = replace_index
            replaced_path = target_final
        except Exception as exc:
            past.append(
                {"role": "assistant", "content": f"第 {replace_index} 张替换没成：{exc}"}
            )

    if done and replaced:
        past.append(
            {"role": "assistant", "content": [{"type": "image", "path": replaced_path}]}
        )
        past.append(
            {
                "role": "assistant",
                "content": f"第 {replaced} 张重画好了，已替换原来那一张（其他张没动）。",
            }
        )
        past.append({"role": "assistant", "content": SERIES_NEXT_STEP})
    elif done:
        show = finals if len(finals) > 1 else (
            [image] if image and Path(image).is_file() else []
        )
        if show:
            past.append(
                {
                    "role": "assistant",
                    "content": [{"type": "image", "path": str(p)} for p in show],
                }
            )
            # A4-6：最后一句换成按场景的「还能怎么改」；113 号：组图给「改第 N 张」的用法
            past.append(
                {
                    "role": "assistant",
                    "content": (
                        SERIES_NEXT_STEP
                        if len(finals) > 1
                        else NEXT_STEPS.get(scenario, NEXT_STEPS["style"])
                    ),
                }
            )
    elif image and Path(image).is_file():
        past.append(
            {
                "role": "assistant",
                "content": "上面是这次没过评审的尝试图，贴出来给你参考（没有存进作品库，也不记进创作记忆）。"
                + FAILED_NEXT.get(scenario, FAILED_NEXT["style"]),
            }
        )
        past.append({"role": "assistant", "content": [{"type": "image", "path": str(image)}]})
    state = dict(state)
    state["session"] = ""
    state["result"] = image if done else ""
    if replaced:
        # 114 号：组图的 3 个 finals 保持原样，这次单张的临时 finals 不写进来
        state["replace_shot"] = 0
        state["replaced"] = replaced
    elif done and len(finals) > 1:
        # 113 号：组图成功时把整组记进 state（后面「改第 N 张 / 重画第 N 张」要用）
        state["finals"] = finals
        rows = [dict(row) for row in (summary.get("shots") or []) if isinstance(row, dict)]
        brief_obj = getattr(runtime, "brief", None)
        # 114 号：把分镜的 visual / title 合并进 rows，「重画第 N 张」才有本张画面可吃
        plan_shots = list(getattr(brief_obj, "shots", None) or [])
        for position, row in enumerate(rows):
            if position >= len(plan_shots):
                break
            for key in ("title", "visual"):
                if not row.get(key) and plan_shots[position].get(key):
                    row[key] = plan_shots[position][key]
        state["shots"] = rows
        state["lore"] = (
            dict(((getattr(brief_obj, "extra", None) or {}).get("lore") or {}))
            if brief_obj is not None
            else {}
        )
    return past, back_to_first, gr.update(visible=True), state


def _on_tune(pending):
    """点「🎛 去手动微调」：把这次的参数回填到右侧表单。"""
    snapshot = dict((pending or {}).get("intent") or {})
    intent = director.Intent(
        action=str(snapshot.get("action") or "create"),
        scenario=str(snapshot.get("scenario") or ""),
        style=str(snapshot.get("style") or ""),
        mode="标准",
        hards=tuple(snapshot.get("hards") or ()),
        goal=str(snapshot.get("goal") or ""),
        concept=dict(snapshot.get("concept") or {}),
    )
    return _form_updates(intent)


# ----------------------------------------------------------------------
# A4-4：创作记忆（只记路径与文字，不存图片二进制）
# ----------------------------------------------------------------------

MEMORY_LIMIT = 12
MEMORY_GOAL_CHARS = 12
MEMORY_LABEL_CHARS = 24
MEMORY_CAPTION_CHARS = 10
MEMORY_HINT_EMPTY = "还没有作品，先做一个。"


def _message_text(content) -> str:
    """Gradio 6 的 Chatbot 会把内容回传成 [{type:text, text:…}]，这里统一压回纯文本。"""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [
            str(part.get("text") or "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        ]
        return "".join(parts).strip()
    return ""


def _memory_record(intent, image, messages) -> dict:
    """一条创作记忆：有创意名就用创意名，否则风格/场景 + 描述前 12 字做标签。"""
    data = intent if isinstance(intent, dict) else {}
    scenario = str(data.get("scenario") or "style").strip() or "style"
    style = str(data.get("style") or "").strip()
    goal = " ".join(str(data.get("goal") or "").split())
    concept_title = str((data.get("concept") or {}).get("title") or "").strip()
    prefix = concept_title or style or SCENARIO_TO_SCENE.get(scenario) or scenario
    tail = goal[:MEMORY_GOAL_CHARS] or "作品"
    now = datetime.now()

    kept = []
    for item in messages or []:
        if not isinstance(item, dict):
            continue
        text = _message_text(item.get("content"))
        if text:
            kept.append({"role": str(item.get("role") or "user"), "content": text})

    return {
        "id": now.strftime("%Y%m%d_%H%M%S"),
        "label": f"{prefix} · {tail}"[:MEMORY_LABEL_CHARS],
        "ts": int(now.timestamp()),
        "scenario": scenario,
        "style": style,
        "mode": "标准",
        "hards": [str(item) for item in (data.get("hards") or [])],
        "goal": goal,
        "concept": dict(data.get("concept") or {}),
        "image": str(image or ""),
        "messages": kept,
    }


def _memory_push(memory, record=None) -> list:
    """最新的排最前，最多留 MEMORY_LIMIT 条（超出丢尾部）。"""
    items = [item for item in (memory or []) if isinstance(item, dict)]
    if record:
        items = [record] + items
    return items[:MEMORY_LIMIT]


def _memory_choices(memory) -> list[str]:
    return [
        str(item.get("label"))
        for item in (memory or [])
        if isinstance(item, dict) and item.get("label")
    ]


def _memory_caption(record) -> str:
    """缩略图的悬停文案：「创意名/风格 · 描述前 10 字」。"""
    data = record if isinstance(record, dict) else {}
    style = str(data.get("style") or "").strip()
    goal = " ".join(str(data.get("goal") or "").split())
    title = str((data.get("concept") or {}).get("title") or "").strip()
    prefix = title or style or SCENARIO_TO_SCENE.get(str(data.get("scenario") or ""), "") or "作品"
    tail = goal[:MEMORY_CAPTION_CHARS]
    return f"{prefix} · {tail}" if tail else prefix


def _memory_records(memory) -> list[dict]:
    """能上墙的记忆：结构合法且图片文件还在（顺序与 Gallery 一一对应）。"""
    records = []
    for item in memory or []:
        if not isinstance(item, dict):
            continue
        image = str(item.get("image") or "")
        if image and Path(image).is_file():
            records.append(item)
    return records


def _memory_items(memory) -> list[tuple[str, str]]:
    """Gallery 的 value：[(图片路径, 悬停文案), ...]。"""
    return [(str(item.get("image")), _memory_caption(item)) for item in _memory_records(memory)]


def _memory_title(items) -> str:
    """侧栏标题：有作品时带条数（键集合不变，标题靠 Gallery 的 change 事件回写）。"""
    count = len(items or [])
    return f"创作记忆 · {count}" if count else "创作记忆"


def _memory_refill(memory):
    """「＋ 新对话」后重灌图墙：只回填记忆里图片还在的作品，不动记忆库。"""
    return gr.update(value=_memory_items(memory))


def _memory_bootstrap(memory):
    """页面加载：把 localStorage 里的记忆灌进图墙，空态提示按条数显隐。"""
    items = _memory_items(memory)
    return (
        gr.update(value=items),
        gr.update(visible=not items),
    )


def _on_go_with_memory(history, pending, memory):
    """「▶ 就按这个做」：先跑原来的 _on_go，成功出图后追加一条创作记忆。

    返回 7 个值：chatbot, chat_go, chat_tune, chat_state, 记忆库, 图墙, 空态提示。
    """
    past = _chat_history(history)
    out = _on_go(history, pending)
    state = dict(out[3] or {})
    record = None
    # 114 号：重画是把原组图里的某张换掉，不算新作品——别让创作记忆多一条重复记录
    if state.get("result") and not state.get("replaced"):
        record = _memory_record(dict(state.get("intent") or {}), state.get("result"), past[-2:])
    memory_now = _memory_push(memory, record)
    items = _memory_items(memory_now)
    return out + (
        memory_now,
        gr.update(value=items),
        gr.update(visible=not items),
        render_tune_box(state),
    )


def _on_confirm(history, pending, memory):
    """98 号：打字确认的收尾——_on_chat 在 state 里打了 _confirm 才真的开跑，否则原样不动。

    返回 9 个值：chatbot, chat_go, chat_tune, chat_state, 记忆库, 图墙, 空态提示, 记忆标题,
    左栏细节清单（v83-2）。
    """
    data = dict(pending or {})
    if not data.pop("_confirm", False):
        return (gr.update(),) * 9
    go = _on_go_with_memory(history, data, memory)
    # go[7] 是细节清单，记忆标题要插在它前面（保持 outputs 顺序：…, memory_title, tune_box）
    return go[:7] + (gr.update(value=_memory_title(_memory_items(go[4]))), go[7])


# A5-1：三条体验脚本 —— 文案 / 内置示例图 / 开场白（点一下自动走完整次）
def _guided_sample(name: str) -> Path:
    """示例图路径：和 load_example 用同一套 assets/samples 口径。"""
    return Path(__file__).resolve().parent.parent / "assets" / "samples" / name


def _bind_guided(index: int):
    """把 chip 下标钉进回调（事件只传 5 个输入值，下标不能混在里面）。"""

    def run(history, scene, mock_flag, pending, memory):
        return _on_guided(index, history, scene, mock_flag, pending, memory)

    return run


def _on_guided(index, history, scene, mock_flag, pending, memory):
    """A5-1 体验脚本：放示例图 → 开场白 → _on_chat 出计划 → _on_go_with_memory 直接出图。

    返回 16 个值：chat_file, chat_in, chatbot, chat_go, chat_tune, chat_state, chat_empty,
    scenario_radio, style_dropdown, hard_group, goal_box,
    memory_store, memory_list, memory_hint, memory_title, 左栏细节清单。
    """
    if not isinstance(index, int) or not 0 <= index < len(GUIDED_SCRIPTS):
        index = 0
    script = GUIDED_SCRIPTS[index]
    sample = _guided_sample(script["sample"])
    past = _chat_history(history)
    intro = {"role": "assistant", "content": script["intro"]}

    # 兜底一：示例图缺失 —— 不动输入框、不排计划，只说明怎么继续
    if not sample.is_file():
        past += [
            intro,
            {
                "role": "assistant",
                "content": (
                    f"示例图缺失：assets/samples/{script['sample']}，"
                    "请先检查 assets/samples/ 或直接在输入框左边 📎 上传一张。"
                ),
            },
        ]
        return (
            gr.update(),
            "",
            past,
            gr.update(),
            gr.update(),
            dict(pending or {}),
            gr.update(visible=False),
        ) + NO_FORM + (gr.update(), gr.update(), gr.update(), gr.update(), gr.update())

    chat = _on_chat(script["text"], past + [intro], scene, mock_flag, str(sample), pending)

    # 兜底二：计划没排出来（缺信息/被拦）—— 不再执行，把 _on_chat 的结果原样铺出去
    if not (chat[4] or {}).get("session"):
        return (
            gr.update(value=str(sample), visible=True),
            chat[1],
            chat[0],
            chat[2],
            chat[3],
            chat[4],
            chat[5],
            chat[6],
            chat[7],
            chat[8],
            chat[9],
            gr.update(),
            gr.update(),
            gr.update(),
            gr.update(),
            chat[10],
        )

    go = _on_go_with_memory(chat[0], chat[4], memory)
    return (
        gr.update(value=str(sample), visible=True),
        chat[1],
        go[0],
        go[1],
        go[2],
        go[3],
        chat[5],
        chat[6],
        chat[7],
        chat[8],
        chat[9],
        go[4],
        go[5],
        go[6],
        gr.update(value=_memory_title(_memory_items(go[4]))),
        render_tune_box(go[3]),
    )


def _on_new_chat():
    """「＋ 新对话」：清空对话与待办状态，空状态回来；不动记忆。"""
    return (
        [],
        {},
        gr.update(visible=True),
        gr.update(visible=False),
        gr.update(visible=False),
        "",
        render_tune_box({}),
    )


def _restore_from_record(record) -> tuple:
    """把一条记忆还原成「对话 + 表单 + 左栏细节清单」：不重跑、不写记忆。

    返回 10 个值：chatbot, chat_empty, chat_tune, chat_go + 4 个表单回填
    + chat_state（给「🎨 风格 / 🖼 原图」跳转用）+ 左栏「细节调试」清单（v84 / 133）。
    """
    data = record if isinstance(record, dict) else {}
    messages = [
        {"role": str(item.get("role") or "assistant"), "content": str(item.get("content") or "")}
        for item in (data.get("messages") or [])
        if isinstance(item, dict) and str(item.get("content") or "").strip()
    ]
    image = str(data.get("image") or "")
    image_ok = bool(image) and Path(image).is_file()
    if image_ok:
        messages.append({"role": "assistant", "content": [{"type": "image", "path": image}]})

    intent = director.Intent(
        action="create",
        scenario=str(data.get("scenario") or "style"),
        style=str(data.get("style") or ""),
        mode="标准",
        hards=tuple(data.get("hards") or ()),
        goal=str(data.get("goal") or ""),
        concept=dict(data.get("concept") or {}),
    )
    # 记忆记录里有的字段都塞进 state：能显示几行细节就显示几行
    new_state = {
        "intent": intent.to_dict(),
        "style": intent.style or "",
        "hards": list(intent.hards),
        "concept": dict(intent.concept or {}),
        "image": image if image_ok else "",
    }
    return (
        messages,
        gr.update(visible=False),
        gr.update(visible=True),
        gr.update(visible=False),
    ) + _form_updates(intent) + (new_state, render_tune_box(new_state))


def _on_pick_memory(evt: gr.SelectData, memory):
    """点第 N 张缩略图：按下标取同一条记忆，交给 _restore_from_record 还原。"""
    records = _memory_records(memory)
    index = getattr(evt, "index", None)
    if isinstance(index, (list, tuple)):
        index = index[0] if index else -1
    if not isinstance(index, int) or not 0 <= index < len(records):
        return (gr.update(),) * 10
    return _restore_from_record(records[index])


# ----------------------------------------------------------------------
# 面板
# ----------------------------------------------------------------------


def _style_choices() -> tuple[list[tuple[str, str]], str]:
    try:
        items = style_lab.list_styles()
    except Exception:
        items = []
    choices = [(style_lab.indented_name(item), item.get("name", "")) for item in items]
    choices = [pair for pair in choices if pair[1]]
    return choices, (choices[0][1] if choices else "")


def build_agent_tab(memory_store=None) -> dict:
    """在 gr.Blocks() 上下文内构建面板，返回固定键的组件字典。

    memory_store 可由外层传入（放在助手上层容器里，页面加载时才能被 hydration）；
    不传则自己建一个，单测里可直接构建。
    """
    choices, default_style = _style_choices()
    # 风格库为空时 default_style 是空串，直接塞进 Dropdown 会触发“空串不在 choices”告警
    initial_style = default_style if choices else None
    hot_choices = hotspot_choices()

    # A4-1：外层两栏 —— 左对话、右原有表单（原内容顺序未动）
    # A4-2：对话为主（6:4）
    # A4-3：左列改成「空状态 → 对话流 → 输入行」，右列改默认关闭的抽屉
    # A4-4：最左侧加「创作记忆」栏（232px，窄屏隐藏）
    with gr.Row(elem_id="agent_row"):
        with gr.Column(scale=0, min_width=248, elem_id="agent_side"):
            new_chat_btn = gr.Button("＋ 新对话", elem_id="agent_new", variant="primary")
            # v83-2（130 号）：细节调试 —— 本次创作的只读清单 + 三个「点着去改」入口
            gr.Markdown(
                "细节调试",
                elem_classes=["agent_side_title"],
                elem_id="agent_tune_title",
            )
            tune_box = gr.HTML(render_tune_box({}), elem_id="agent_tune_box")
            with gr.Row(elem_id="agent_tune_row"):
                tune_go_style = gr.Button(
                    "🎨 风格", size="sm", elem_id="tune_go_style",
                    elem_classes=["ag-tune-btn"], scale=1,
                )
                tune_go_img = gr.Button(
                    "🖼 原图", size="sm", elem_id="tune_go_img",
                    elem_classes=["ag-tune-btn"], scale=1,
                )
            tune_go_more = gr.Button(
                "🎛 更多微调", size="sm", elem_id="tune_go_more",
                elem_classes=["ag-tune-btn"],
            )
            gr.Markdown(
                "字幕 / 画幅 / 梗 直接跟助手说，比如「字幕改成…」",
                elem_classes=["ag-tune-note"],
            )
            gr.Markdown("---", elem_classes=["ag-tune-divider"])
            memory_title = gr.Markdown("创作记忆", elem_classes=["agent_side_title"])
            # A4-5：Radio → Gallery（两列 88×88 缩略图墙，点击不弹大图）
            memory_list = gr.Gallery(
                value=[],
                columns=2,
                rows=3,
                height="auto",
                object_fit="cover",
                allow_preview=False,
                buttons=[],
                show_label=False,
                elem_id="agent_memory",
            )
            memory_hint = gr.Markdown(MEMORY_HINT_EMPTY, elem_classes=["agent_side_hint"])

        with gr.Column(scale=6, min_width=300, elem_id="agent_chat_col"):
            with gr.Column(visible=True, elem_id="agent_empty") as chat_empty:
                gr.Markdown(
                    "<div class='ag-empty'>"
                    "<div class='ag-empty-icon'>✦</div>"
                    "<div class='ag-empty-t'>今天想创作点什么？</div>"
                    "<div class='ag-empty-s'>我是你的创作助手 —— 说说你的想法，我来挑场景、调参数、把图做出来。</div>"
                    # v83-3（131 号）：能力引导一句小字，全站功能引导都收在助手里
                    "<div class='ag-caps'>"
                    "<span>✎ 说需求直接出图</span>"
                    "<span>🎞 组图 / 字幕</span>"
                    "<span>🌐 联网找梗</span>"
                    "<span>🎛 不满意 → 左栏「细节调试」点着改</span>"
                    "</div>"
                    "</div>"
                )
                with gr.Row(elem_id="agent_chips", elem_classes=["ag-chips"]):
                    chip1 = gr.Button("做一张水彩头像", elem_classes=["ag-chip"], size="sm")
                    chip2 = gr.Button("来张梗图", elem_classes=["ag-chip"], size="sm")
                    chip3 = gr.Button("把这张图调成电影感", elem_classes=["ag-chip"], size="sm")
            chatbot = gr.Chatbot(label="对话", show_label=False, elem_id="agent_chat_log",
                                 sanitize_html=False)
            with gr.Row(elem_id="agent_actions"):
                chat_go = gr.Button("▶ 就按这个做", variant="primary", visible=False, scale=0)
                chat_tune = gr.Button(
                    "🎛 去手动微调", variant="secondary", visible=False, scale=0
                )
            with gr.Row(elem_id="agent_composer"):
                chat_file = gr.Image(
                    type="filepath",
                    show_label=False,
                    height=36,
                    width=36,
                    sources=["upload"],
                    elem_id="chat_file",
                )
                chat_in = gr.Textbox(
                    placeholder="描述你想做的图，或问问功能怎么用…",
                    lines=1,
                    max_lines=4,
                    show_label=False,
                    container=False,
                    elem_id="agent_chat_in",
                )
                chat_send = gr.Button("➤", variant="primary", elem_id="agent_send")
            # v82-2：输入提示行（空态由 CSS 隐藏，有对话时贴底显示）
            agent_hint = gr.Markdown(
                "Enter 发送 · Shift+Enter 换行 · 📎 上传参考图（1–2 张最稳）",
                elem_id="agent_hint",
                elem_classes=["ag-hint"],
            )
            chat_state = gr.State({})

        with gr.Column(scale=4, min_width=340, visible=False, elem_id="agent_params") as agent_params_col:
            with gr.Row(elem_id="agent_params_head"):
                gr.Markdown("#### 手动微调", scale=1)
                chat_clear = gr.Button(
                    "清空对话", size="sm", variant="secondary", scale=0, elem_id="agent_clear"
                )
                params_close = gr.Button(
                    "✕", scale=0, elem_classes=["agent_icon_btn"], elem_id="agent_params_close"
                )
            with gr.Row(elem_id="agent_params_body"):
                with gr.Column(scale=4):
                    with gr.Row():
                        gr.Markdown("**三步出图** · 选场景传图 → 生成计划 → 开始创作")
                        example_btn = gr.Button("载入示例", size="sm", variant="secondary", scale=0)
                    scenario_radio = gr.Radio(SCENE_CHOICES, value=SCENE_STYLE, label="① 场景")
                    input_image = gr.Image(type="filepath", label="① 上传原图（风格化）")
                    compose_files = gr.File(
                        file_count="multiple",
                        file_types=["image"],
                        type="filepath",
                        label="① 参考图（1–3 张，顺序：主角 → 场景 → 元素）",
                        visible=False,
                    )
                    compose_hint = gr.Markdown(
                        "参考图顺序：第 1 张当主角，其余当场景/元素；当前单方案只出 1 张。",
                        visible=False,
                    )
                    style_dropdown = gr.Dropdown(
                        choices=choices,
                        value=initial_style,
                        label="② 风格（必选）",
                    )
                    hard_group = gr.CheckboxGroup(
                        list(HARD_OPTIONS),
                        value=["不改脸", "不加字"],
                        label="③ 硬要求",
                    )
                    with gr.Accordion("不知道怎么写？回答 3 个问题", open=False):
                        q_kind = gr.Radio(
                            [
                                ("给整张图换画风", "style"),
                                ("把多个元素合成一张", "compose"),
                                ("只调色 / 调光", "color"),
                                ("做一张梗图", "meme"),
                                ("给单个角色换画风", "element"),
                            ],
                            value="style",
                            label="① 你想做什么",
                        )
                        q_style = gr.Dropdown(choices=choices, value=initial_style, label="② 想要什么感觉")
                        q_subject = gr.Textbox(
                            label="③ 画面里最重要的是什么",
                            placeholder="比如：一只柯基、雨夜街头",
                        )
                        q_btn = gr.Button("帮我写一句")
                    hotspot_dropdown = gr.Dropdown(
                        choices=hot_choices,
                        value=None,
                        label="热点（可选，本地缓存，已过滤）",
                        interactive=bool(hot_choices),
                    )
                    hotspot_apply_btn = gr.Button(
                        "用热点起稿",
                        variant="secondary",
                        interactive=bool(hot_choices),
                    )
                    direction_radio = gr.Radio(
                        choices=[],
                        value=None,
                        label="创作方向（选热点后生成）",
                        visible=False,
                    )
                    hotspot_hint = gr.Markdown("没合适的就跳过，直接写描述。")
                    goal_box = gr.Textbox(
                        label="一句话描述",
                        placeholder="把这张图改成水彩，暖色胶片、低饱和",
                    )
                    extra_box = gr.Textbox(
                        label="补充一句",
                        placeholder="比如：不要背景文字、脸别变",
                    )
                    max_images_slider = gr.Slider(1, 3, value=2, step=1, label="最多生成几张")
                    mock_check = gr.Checkbox(
                        value=default_mock(),
                        label="演练模式（不调模型、不花钱）",
                    )
                    with gr.Row():
                        plan_btn = gr.Button("生成计划", variant="primary", scale=2)
                        run_btn = gr.Button("开始创作", variant="secondary", scale=2)
                    with gr.Row():
                        downgrade_btn = gr.Button("按建议重来（1 张）", scale=0, visible=False)
                        reset_btn = gr.Button("重置", scale=0)

                with gr.Column(scale=7):
                    plan_md = gr.Markdown("")
                    status_md = gr.Markdown("")
                    with gr.Accordion("每次尝试（默认收起）", open=False):
                        gallery = gr.Gallery(label="每次尝试", columns=3, height=180, visible=False)
                    final_image = gr.Image(
                        type="filepath", label="成品", interactive=False, visible=False, height=420
                    )
                    compare_image = gr.Image(
                        type="filepath",
                        label="原图 / 成品对照",
                        interactive=False,
                        visible=False,
                        height=360,
                    )
                    meta_md = gr.Markdown("")
                    with gr.Accordion("使用说明 · 名词解释", open=False):
                        gr.Markdown(
                            "- **创意概念**：每次创作前，助手先给一个有记忆点的创意（作品名 + 一句话梗/故事 + 画面要点），写进 prompt 再出图——做出来的不是只换了层画风。\n"
                            "- **标准渲染**：后端调好的一套默认口径——主体身份、标志性特征与姿态保住，画风完整重译，背景、氛围与细节按画风重新经营；不用再选强度档位。\n"
                            "- **硬要求**：勾了就写进 prompt 的硬约束，评审会拿它判“不合格”。\n"
                            "- **演练模式**：勾着不花钱、不出网，只走流程；取消才真调模型。\n"
                            "- **第 1 次通过**：第一次生成就过评审，不需要重跑。\n"
                            "- **预算**：一次运行最多几张图、多少钱、多少秒，超了直接停。"
                        )

    session_state = gr.State("")
    # 记录「由按钮自动填入」的描述，切场景时判断该不该清空（State 不可见，不算控件）
    auto_goal = gr.State("")
    # A4-4：创作记忆存浏览器本地（只存路径与文字，不存图片二进制）
    agent_memory_store = (
        memory_store
        if memory_store is not None
        else gr.BrowserState([], storage_key="studio_agent_memory_v1")
    )

    example_btn.click(
        load_example,
        inputs=None,
        outputs=[
            scenario_radio,
            input_image,
            compose_files,
            compose_hint,
            style_dropdown,
            max_images_slider,
            goal_box,
            auto_goal,
        ],
    )

    q_btn.click(
        lambda kind, style, subject: _on_copilot(kind, style, subject, choices, default_style),
        inputs=[q_kind, q_style, q_subject],
        outputs=[
            scenario_radio,
            input_image,
            compose_files,
            compose_hint,
            style_dropdown,
            max_images_slider,
            goal_box,
            auto_goal,
        ],
    )

    # 用 .input（仅用户操作触发）而不是 .change：
    # 「载入示例」「三问起稿」也会程序化改场景，.change 会在同一轮把刚填好的描述立刻清掉
    scenario_radio.input(
        lambda scene, auto_goal_value, goal_text: _on_scene_change(
            scene, choices, default_style, auto_goal_value, goal_text
        ),
        inputs=[scenario_radio, auto_goal, goal_box],
        outputs=[
            input_image,
            compose_files,
            compose_hint,
            style_dropdown,
            max_images_slider,
            goal_box,
            auto_goal,
        ],
    )

    plan_btn.click(
        _on_plan,
        inputs=[
            scenario_radio,
            input_image,
            compose_files,
            style_dropdown,
            hard_group,
            goal_box,
            extra_box,
            max_images_slider,
            mock_check,
            hotspot_dropdown,
        ],
        outputs=[session_state, plan_md, status_md, gallery, final_image, compare_image, meta_md],
    )
    hotspot_apply_btn.click(
        _on_hotspot_apply,
        inputs=[hotspot_dropdown, goal_box, style_dropdown, extra_box],
        outputs=[direction_radio, goal_box, style_dropdown, extra_box, hotspot_hint, auto_goal],
    )
    direction_radio.change(
        _on_direction_change,
        inputs=[hotspot_dropdown, direction_radio, goal_box, style_dropdown, extra_box],
        outputs=[goal_box, extra_box, hotspot_hint],
    )
    downgrade_btn.click(
        _on_downgrade,
        inputs=[session_state],
        outputs=[max_images_slider, status_md],
    )
    run_btn.click(
        _on_run,
        inputs=[session_state],
        outputs=[status_md, gallery, final_image, compare_image, meta_md, downgrade_btn],
    )
    reset_btn.click(
        _on_reset,
        inputs=[session_state],
        outputs=[session_state, plan_md, status_md, gallery, final_image, compare_image, meta_md],
    )
    # A4-1 对话区：发送 / 回车提交；A4-2：确认执行 + 去微调；A4-3：欢迎 chip 直接发
    _chat_inputs = [chat_in, chatbot, scenario_radio, mock_check, chat_file, chat_state]
    _chat_outputs = [
        chatbot,
        chat_in,
        chat_go,
        chat_tune,
        chat_state,
        chat_empty,
        scenario_radio,
        style_dropdown,
        hard_group,
        goal_box,
        tune_box,
    ]
    # 98 号：打字确认——发完消息后接一步收尾；只有 _on_chat 打了 _confirm 标记才会真的开跑
    _confirm_inputs = [chatbot, chat_state, agent_memory_store]
    _confirm_outputs = [
        chatbot,
        chat_go,
        chat_tune,
        chat_state,
        agent_memory_store,
        memory_list,
        memory_hint,
        memory_title,
        tune_box,
    ]
    chat_send.click(_on_chat, inputs=_chat_inputs, outputs=_chat_outputs).then(
        _on_confirm, inputs=_confirm_inputs, outputs=_confirm_outputs
    )
    chat_in.submit(_on_chat, inputs=_chat_inputs, outputs=_chat_outputs).then(
        _on_confirm, inputs=_confirm_inputs, outputs=_confirm_outputs
    )
    # A5-1：体验脚本——点 chip 自动放示例图 + 自动确认执行，一次走完整条链
    _guided_outputs = [
        chat_file,
        chat_in,
        chatbot,
        chat_go,
        chat_tune,
        chat_state,
        chat_empty,
        scenario_radio,
        style_dropdown,
        hard_group,
        goal_box,
        agent_memory_store,
        memory_list,
        memory_hint,
        memory_title,
        tune_box,
    ]
    for _idx, _chip in enumerate((chip1, chip2, chip3)):
        _chip.click(
            _bind_guided(_idx),
            inputs=[chatbot, scenario_radio, mock_check, chat_state, agent_memory_store],
            outputs=_guided_outputs,
        )
    chat_clear.click(
        lambda: ([], "", gr.update(visible=True)),
        outputs=[chatbot, chat_in, chat_empty],
    )
    params_close.click(lambda: gr.update(visible=False), outputs=[agent_params_col])
    # A4-5：标题条数跟着图墙走（不往返回字典里加键，标题由图墙自己回写）
    # .change 覆盖「刷新回填」，.then 补上「第一次出图」（首个 change 拿不到新值）
    chat_go.click(
        _on_go_with_memory,
        inputs=[chatbot, chat_state, agent_memory_store],
        outputs=[
            chatbot,
            chat_go,
            chat_tune,
            chat_state,
            agent_memory_store,
            memory_list,
            memory_hint,
            tune_box,
        ],
    ).then(
        lambda items: gr.update(value=_memory_title(items)),
        inputs=[memory_list],
        outputs=[memory_title],
    )
    chat_tune.click(
        _on_tune,
        inputs=[chat_state],
        outputs=[scenario_radio, style_dropdown, hard_group, goal_box],
    )
    # A4-4：新对话 + 记忆列表（用 .input，程序化改 choices 不会误触还原）
    new_chat_btn.click(
        _on_new_chat,
        inputs=None,
        outputs=[chatbot, chat_state, chat_empty, chat_go, chat_tune, chat_in, tune_box],
    ).then(
        # v84 验收修：新对话只清对话与细节清单，「创作记忆」图墙按记忆库重新回填
        # （原来是清成 []，墙上作品会在点「＋ 新对话」后凭空消失，刷新才回来）
        _memory_refill,
        inputs=[agent_memory_store],
        outputs=[memory_list],
    )
    memory_list.select(
        _on_pick_memory,
        inputs=[agent_memory_store],
        outputs=[
            chatbot,
            chat_empty,
            chat_tune,
            chat_go,
            scenario_radio,
            style_dropdown,
            hard_group,
            goal_box,
            chat_state,
            tune_box,
        ],
    )

    # A4-5：标题条数跟着图墙走（不往返回字典里加键，标题由 Gallery 的 change 回写）
    memory_list.change(
        lambda items: gr.update(value=_memory_title(items)),
        inputs=[memory_list],
        outputs=[memory_title],
    )

    return {
        "chat_empty": chat_empty,
        "chip1": chip1,
        "chip2": chip2,
        "chip3": chip3,
        "params": agent_params_col,
        "params_close": params_close,
        "chatbot": chatbot,
        "chat_in": chat_in,
        "chat_send": chat_send,
        "chat_clear": chat_clear,
        "chat_state": chat_state,
        # v82-2：输入提示行（单独键，不进任何按位置解包的输出列表）
        "agent_hint": agent_hint,
        "chat_file": chat_file,
        "chat_go": chat_go,
        "chat_tune": chat_tune,
        # A4-4：左侧「创作记忆」栏
        "new_chat": new_chat_btn,
        # v83-2（130 号）：左栏「细节调试」
        "tune_box": tune_box,
        "tune_go_style": tune_go_style,
        "tune_go_img": tune_go_img,
        "tune_go_more": tune_go_more,
        "memory_list": memory_list,
        "memory_hint": memory_hint,
        "memory_store": agent_memory_store,
        "scene": scenario_radio,
        "input": input_image,
        "compose_files": compose_files,
        "style": style_dropdown,
        "hard": hard_group,
        "hotspot": hotspot_dropdown,
        "hotspot_apply": hotspot_apply_btn,
        "direction": direction_radio,
        "hotspot_hint": hotspot_hint,
        "goal": goal_box,
        "extra": extra_box,
        "max_images": max_images_slider,
        "mock": mock_check,
        "plan_btn": plan_btn,
        "run_btn": run_btn,
        "reset_btn": reset_btn,
        "session": session_state,
        "auto_goal": auto_goal,
        "plan": plan_md,
        "status": status_md,
        "gallery": gallery,
        "final": final_image,
        "compare": compare_image,
        "meta": meta_md,
        # v83-3（131 号）：悬浮小窗「发过去」要复用与 chat_send 完全相同的发送链
        "send_fn": _on_chat,
        "send_inputs": _chat_inputs,
        "send_outputs": _chat_outputs,
        "confirm_fn": _on_confirm,
        "confirm_inputs": _confirm_inputs,
        "confirm_outputs": _confirm_outputs,
    }
