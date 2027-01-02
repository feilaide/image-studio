"""整站冒烟脚本（e2e smoke）——需要先启动工作台，再用 Playwright 走一遍关键动线。

用法：
    py app.py                       # 另开一个窗口，先把工作台跑起来（默认 7860）
    py e2e_smoke.py                 # 默认探测 http://127.0.0.1:7860/
    py e2e_smoke.py --url http://127.0.0.1:7865/
    py e2e_smoke.py --shots out_dir # 额外保存关键截图

v83-1（129 号）：首屏是「创作助手独立门户」——全局侧栏移出屏幕、面板铺满；手动三模块从顶栏「🛠 手动调试」进，
手动页 / 资产库右下角有悬浮球「✦ 创作助手」。
v83-2（130 号）：助手左栏「细节调试」列出本次创作细节，三个按钮分别跳风格渲染 / 带原图 / 开手动微调抽屉。
v83-3（131 号）：悬浮球升级成小窗（问一句带回助手 / 回到创作助手）。
132 号：创作工坊 = 单页「手动合成」（无 4 步子 Tab）；风格渲染只剩主链路 + 一个折叠的「新建风格」。
134 号：发送后的等待反馈 —— 藏原生 processing 浮层、hero 先退场、发送键变淡、「正在想…」三点气泡。

检查项（任意一项 FAIL 则退出码 1）：
    1. 1440×900 首屏：全局侧栏不可见、#agent_desk 宽 ≥ 1300、无整页滚动/横向溢出、悬浮球不可见、🛠 可见、三张建议卡一行、hero 四段能力小字
    1b. 等待反馈：静息不带 ag-busy、原生 status-tracker 被藏；进 busy 后 hero 藏 / 气泡可见 / 发送键不可点 / 无溢出；退出后复原
    2. 左栏「细节调试」：标题 / 空态 / 三个跳转按钮；🎛 开抽屉并可关；🎨 跳风格渲染页（侧栏与球回来）
    3. 点悬浮球 → 小窗打开 → 「回到创作助手」回首页（侧栏隐藏、球与小窗都消失）
    4. 点 🛠 手动调试 → 创作工坊 / 侧栏回来 / .adv-bar 可见 / 悬浮球出现 / nav-studio 高亮
    5. 创作工坊单页：无子 Tab；左列输入、右列结果都在；无横向溢出
    6. 手动页：球开窗 → ✕ 收起 → 再开 → 回助手；风格渲染页 / 「← 回到创作助手」同理
    7. 风格渲染页：主链路在、正文无「结果反哺 / 子风格」
    8. 智能调色页：开始处理 / 一键 AI 自动调色 / 保存图片 都在
    9. 资产库（风格库）→ 小窗 → 回助手且资产库视图退场
    9b. 元素角色库页「🌐 联网找图」：面板默认收起 → 点开出关键词/搜索/保存 → 「收起」消失（不点搜索，不真联网）
    9c. 切演练模式发一句「帮我找一张塔菲的图放到元素角色库」→ 回「演练模式不联网」+ 手动入口；发完 busy 态自动复原
   10. 606×695：无横向溢出、面板可见；手动页里球可见、小窗可打开且不溢出
   11. 全程无 pageerror、无断图
"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright


def _parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:7860/")
    ap.add_argument("--shots", default="")
    ap.add_argument("--channel", default=os.environ.get("SMOKE_CHANNEL", "msedge"))
    return ap.parse_args()


GEO_JS = """() => {
  const q = s => document.querySelector(s);
  const vis = el => { if (!el) return false; const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return !!(r.width || r.height) && cs.display !== 'none' && cs.visibility !== 'hidden'
      && r.right > 0 && r.left < window.innerWidth; };
  const r = el => { if (!el) return null; const b = el.getBoundingClientRect();
    return {x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.width), h: Math.round(b.height)}; };
  const nav = q('.module-nav.active');
  const tab = q('#main_tabs [role=tab][aria-selected=true]');
  const chips = Array.from(document.querySelectorAll('#agent_chips button')).map(b => {
    const rect = b.getBoundingClientRect();
    return {x: Math.round(rect.x), y: Math.round(rect.y), w: Math.round(rect.width), h: Math.round(rect.height)};
  });
  return {
    docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    docScrollH: document.documentElement.scrollHeight,
    innerH: window.innerHeight,
    sidebar: vis(q('.sidebar')),
    desk: r(q('#agent_desk')), deskVis: vis(q('#agent_desk')),
    floatVis: vis(q('#agent_float')), manualVis: vis(q('#agent_manual')),
    advBar: Array.from(document.querySelectorAll('.adv-bar')).some(el => vis(el)),
    styleBrowser: vis(q('#style_browser_view')),
    chips,
    empty: (q('#agent_empty') ? q('#agent_empty').innerText : ''),
    activeNav: nav ? nav.innerText.trim() : '',
    activeTab: tab ? tab.innerText.trim() : '',
    hasFab: !!q('#agent_fab'), hasQuick: !!q('.quick_start_row'),
    tuneTitle: (q('#agent_tune_title') ? q('#agent_tune_title').innerText.trim() : ''),
    tuneBox: (q('#agent_tune_box') ? q('#agent_tune_box').innerText.trim() : ''),
    tuneVisible: vis(q('#agent_tune_box')),
    tuneBtns: ['#tune_go_style', '#tune_go_img', '#tune_go_more'].map(s => vis(q(s))),
    tuneRows: document.querySelectorAll('#agent_tune_box .ag-tune-row').length,
    paramsVis: vis(q('#agent_params')),
    floatPanel: vis(q('#agent_float_panel')),
    floatPanelRect: r(q('#agent_float_panel')),
    capsVis: vis(q('.ag-caps')),
    capsText: (q('.ag-caps') ? q('.ag-caps').innerText.replace(/\\s+/g, ' ').trim() : ''),
    capsCount: document.querySelectorAll('.ag-caps span').length,
    chatInput: (q('#agent_chat_in textarea') ? q('#agent_chat_in textarea').value : ''),
    brokenImgs: Array.from(document.querySelectorAll('img')).filter(i => {
      const rect = i.getBoundingClientRect();
      return (rect.width || rect.height) && i.complete && i.naturalWidth === 0;
    }).length,
  };
}"""


PAGE_JS = """() => {
  const vis = el => { if (!el) return false; const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return !!(r.width || r.height) && cs.display !== 'none' && cs.visibility !== 'hidden'
      && r.right > 0 && r.left < window.innerWidth; };
  const r = el => { if (!el) return null; const b = el.getBoundingClientRect();
    return {x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.width),
            h: Math.round(b.height), bottom: Math.round(b.bottom)}; };
  const ids = {};
  ['studio_role', 'studio_scene_img', 'studio_scene_text', 'studio_elems', 'studio_style',
   'studio_provider', 'studio_extra', 'studio_prompt_btn', 'studio_preview_btn',
   'studio_preview_img', 'studio_save_btn', 'studio_send_btn'
  ].forEach(i => ids[i] = vis(document.querySelector('#' + i)));
  return {
    ids,
    text: document.body.innerText,
    stepTabs: document.querySelectorAll('#studio_steps, [id^="step_"]').length,
    tabCount: document.querySelectorAll('#main_tabs [role=tab]').length,
    promptBtnBottom: (r(document.querySelector('#studio_prompt_btn')) || {}).bottom || 0,
    previewRect: r(document.querySelector('#studio_preview_img')),
    innerH: window.innerHeight,
    docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  };
}"""


def wait_tab(pg, name, timeout=10000):
    expr = ("(n) => { const t = document.querySelector('#main_tabs [role=tab][aria-selected=true]');"
            " return !!t && t.innerText.trim() === n; }")
    try:
        pg.wait_for_function(expr, arg=name, timeout=timeout)
    except Exception:
        pass


def wait_flag(pg, expr, timeout=10000):
    try:
        pg.wait_for_function(expr, timeout=timeout)
    except Exception:
        pass


def main():
    args = _parse_args()
    shots = args.shots
    if shots:
        os.makedirs(shots, exist_ok=True)
    results = []
    errors = []

    def check(name, ok, detail=""):
        results.append((name, bool(ok), detail))

    with sync_playwright() as p:
        br = p.chromium.launch(channel=args.channel, headless=True)
        ctx = br.new_context(viewport={"width": 1440, "height": 900})
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: errors.append(str(e)[:200]))
        pg.goto(args.url, wait_until="domcontentloaded")
        pg.wait_for_selector("#agent_desk", timeout=30000)
        pg.wait_for_timeout(3000)

        first = pg.evaluate(GEO_JS)
        desk = first["desk"] or {}
        if shots:
            pg.screenshot(path=os.path.join(shots, "01_portal.png"))
        check("首屏全局侧栏隐藏", not first["sidebar"], "sidebar=%s" % first["sidebar"])
        check("首屏 #agent_desk 宽 ≥ 1300", first["deskVis"] and desk.get("w", 0) >= 1300, str(desk))
        check("首屏无整页纵向滚动", first["docScrollH"] <= first["innerH"] + 2,
              "scrollH=%s innerH=%s" % (first["docScrollH"], first["innerH"]))
        check("首屏无横向溢出", first["docOverflow"] == 0, "overflow=%s" % first["docOverflow"])
        check("首屏悬浮球隐藏", not first["floatVis"], "float=%s" % first["floatVis"])
        check("首屏 🛠 手动调试可见", first["manualVis"], "manual=%s" % first["manualVis"])
        rows = {(c["y"]) for c in first["chips"]}
        widths = {c["w"] for c in first["chips"]}
        check("三张建议卡仍一行等宽",
              len(first["chips"]) == 3 and len(rows) == 1 and len(widths) == 1,
              "chips=%s" % first["chips"])
        check("空态文案在", "今天想创作点什么" in first["empty"], first["empty"][:30])
        check("hero 能力小字（四段）", first["capsVis"] and first["capsCount"] == 4,
              "caps=%s n=%s" % (first["capsVis"], first["capsCount"]))
        check("能力小字含细节调试引导", "细节调试" in first["capsText"], first["capsText"][:40])

        # 1b) 左栏「细节调试」清单 + 三个按项跳转
        check("左栏细节调试标题", first["tuneTitle"] == "细节调试", first["tuneTitle"])
        check("细节清单空态可见", first["tuneVisible"] and "出了方案后" in first["tuneBox"],
              first["tuneBox"][:30])
        check("三个跳转按钮可见", all(first["tuneBtns"]), str(first["tuneBtns"]))

        # 1b-2) 134：等待反馈（藏原生 processing 浮层 + 自己的「正在想…」气泡）
        busy_js = """() => {
          const d = document.querySelector('#agent_desk');
          const st = d ? d.querySelector('[data-testid="status-tracker"]') : null;
          const b = d ? d.querySelector('.ag-thinking') : null;
          const send = document.querySelector('#agent_send');
          const empty = document.querySelector('#agent_empty');
          const vis = el => { if (!el) return false; const r = el.getBoundingClientRect();
            return !!(r.width || r.height) && getComputedStyle(el).display !== 'none'; };
          return {
            busy: !!d && d.classList.contains('ag-busy'),
            trackerDisplay: st ? getComputedStyle(st).display : '',
            bubbleVis: vis(b),
            bubbleText: b ? b.innerText.replace(/\\s+/g, ' ').trim() : '',
            emptyVis: vis(empty),
            sendEvents: send ? getComputedStyle(send).pointerEvents : '',
            overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          };
        }"""
        rest = pg.evaluate(busy_js)
        check("134 静息态不带 ag-busy", not rest["busy"], "busy=%s" % rest["busy"])
        check("134 原生 processing 浮层被藏",
              rest["trackerDisplay"] in ("", "none"), "display=%s" % rest["trackerDisplay"])
        pg.evaluate("() => window.__studioAgentBusyEnter && window.__studioAgentBusyEnter('正在想…')")
        pg.wait_for_timeout(300)
        busy = pg.evaluate(busy_js)
        if shots:
            pg.screenshot(path=os.path.join(shots, "01d_busy_state.png"))
        check("134 进 busy → 加 ag-busy", busy["busy"], "busy=%s" % busy["busy"])
        check("134 进 busy → hero 藏起来", not busy["emptyVis"], "empty=%s" % busy["emptyVis"])
        check("134 进 busy → 「正在想…」气泡可见",
              busy["bubbleVis"] and "正在想" in busy["bubbleText"], busy["bubbleText"][:30])
        check("134 进 busy → 发送键变淡不可点", busy["sendEvents"] == "none",
              "pointer-events=%s" % busy["sendEvents"])
        check("134 busy 态无横向溢出", busy["overflow"] == 0, "overflow=%s" % busy["overflow"])
        pg.evaluate("() => window.__studioAgentBusyExit && window.__studioAgentBusyExit()")
        pg.wait_for_timeout(300)
        after = pg.evaluate(busy_js)
        check("134 退出 busy → 复原（hero 回来 / 气泡没了）",
              (not after["busy"]) and after["emptyVis"] and not after["bubbleVis"],
              "busy=%s empty=%s bubble=%s" % (after["busy"], after["emptyVis"], after["bubbleVis"]))
        pg.click("#tune_go_more")
        wait_flag(pg, "() => { const p = document.querySelector('#agent_params');"
                       " return !!p && (p.offsetWidth || p.offsetHeight); }")
        pg.wait_for_timeout(500)
        check("🎛 更多微调 → 打开参数抽屉", pg.evaluate(GEO_JS)["paramsVis"], "params")
        pg.click("#agent_params_close")
        wait_flag(pg, "() => { const p = document.querySelector('#agent_params');"
                       " return !p || !(p.offsetWidth || p.offsetHeight); }")
        check("参数抽屉可关闭", not pg.evaluate(GEO_JS)["paramsVis"], "params")
        pg.click("#tune_go_style")
        wait_tab(pg, "风格渲染")
        pg.wait_for_timeout(900)
        jump = pg.evaluate(GEO_JS)
        if shots:
            pg.screenshot(path=os.path.join(shots, "01b_tune_jump_style.png"))
        check("🎨 风格 → 跳风格渲染页", jump["activeTab"] == "风格渲染", jump["activeTab"])
        check("🎨 风格 → 侧栏与悬浮球回来", jump["sidebar"] and jump["floatVis"],
              "sidebar=%s float=%s" % (jump["sidebar"], jump["floatVis"]))
        pg.click("#agent_float")
        wait_flag(pg, "() => { const p = document.querySelector('#agent_float_panel');"
                       " return !!p && (p.offsetWidth || p.offsetHeight); }")
        pg.wait_for_timeout(400)
        if shots:
            pg.screenshot(path=os.path.join(shots, "01c_float_panel.png"))
        panel = pg.evaluate(GEO_JS)
        check("点球 → 悬浮小窗打开", panel["floatPanel"], str(panel["floatPanelRect"]))
        check("小窗不盖住主输入区", panel["floatPanelRect"]["w"] <= 360,
              str(panel["floatPanelRect"]))
        pg.click("#agent_float_home")
        wait_tab(pg, "创作助手")
        pg.wait_for_timeout(800)
        back_tune = pg.evaluate(GEO_JS)
        check("小窗「回到创作助手」→ 回助手",
              back_tune["deskVis"] and not back_tune["sidebar"] and not back_tune["floatPanel"],
              "desk=%s sb=%s panel=%s" % (back_tune["deskVis"], back_tune["sidebar"],
                                          back_tune["floatPanel"]))
        check("回助手后清单仍是空态",
              back_tune["tuneVisible"] and "出了方案后" in back_tune["tuneBox"],
              back_tune["tuneBox"][:30])

        # 2) 🛠 手动调试
        pg.click("#agent_manual")
        wait_tab(pg, "创作工坊")
        wait_flag(pg, "() => Array.from(document.querySelectorAll('.adv-bar'))"
                       ".some(b => b.offsetWidth || b.offsetHeight)")
        wait_flag(pg, "() => !!document.querySelector('.module-nav.active')")
        pg.wait_for_timeout(700)
        manual = pg.evaluate(GEO_JS)
        if shots:
            pg.screenshot(path=os.path.join(shots, "02_manual_studio.png"))
        check("🛠 → 创作工坊", manual["activeTab"] == "创作工坊", manual["activeTab"])
        check("🛠 → 侧栏回来", manual["sidebar"], "sidebar=%s" % manual["sidebar"])
        check("🛠 → 侧栏高亮创作工坊", "创作工坊" in manual["activeNav"], manual["activeNav"])
        check("🛠 → 高级模式条可见", manual["advBar"], "adv=%s" % manual["advBar"])
        check("🛠 → 悬浮球出现", manual["floatVis"], "float=%s" % manual["floatVis"])

        # 2b) 132：创作工坊 = 单页「手动合成」（左输入 / 右结果，无 4 步子 Tab）
        studio = pg.evaluate(PAGE_JS)
        left_keys = ("studio_role", "studio_scene_text", "studio_elems", "studio_style",
                     "studio_provider", "studio_extra", "studio_prompt_btn")
        right_keys = ("studio_preview_btn", "studio_preview_img", "studio_save_btn", "studio_send_btn")
        check("创作工坊无 4 步子 Tab",
              studio["stepTabs"] == 0 and studio["tabCount"] == 4,
              "stepTabs=%s tabs=%s" % (studio["stepTabs"], studio["tabCount"]))
        check("创作工坊左列输入可见", all(studio["ids"][k] for k in left_keys),
              str({k: studio["ids"][k] for k in left_keys}))
        check("创作工坊右列结果可见", all(studio["ids"][k] for k in right_keys),
              str({k: studio["ids"][k] for k in right_keys}))
        check("创作工坊生成总提示词在一屏内",
              studio["promptBtnBottom"] <= studio["innerH"] + 4,
              "bottom=%s innerH=%s" % (studio["promptBtnBottom"], studio["innerH"]))
        check("创作工坊单页无横向溢出", studio["docOverflow"] == 0,
              "overflow=%s" % studio["docOverflow"])
        check("创作工坊正文无向导字样",
              not any(t in studio["text"] for t in ("① 准备", "② 设计", "③ 合成", "④ 成品", "进入设计")),
              studio["text"][:80])

        # 3) 悬浮球：开窗 → ✕ 收起 → 再开 → 「回到创作助手」
        pg.click("#agent_float")
        wait_flag(pg, "() => { const p = document.querySelector('#agent_float_panel');"
                       " return !!p && (p.offsetWidth || p.offsetHeight); }")
        pg.wait_for_timeout(400)
        check("手动页点球 → 小窗打开", pg.evaluate(GEO_JS)["floatPanel"], "panel")
        pg.click("#agent_float_close")
        wait_flag(pg, "() => { const p = document.querySelector('#agent_float_panel');"
                       " return !p || !(p.offsetWidth || p.offsetHeight); }")
        check("小窗 ✕ 收起", not pg.evaluate(GEO_JS)["floatPanel"], "panel")
        pg.click("#agent_float")
        wait_flag(pg, "() => { const p = document.querySelector('#agent_float_panel');"
                       " return !!p && (p.offsetWidth || p.offsetHeight); }")
        pg.wait_for_timeout(300)
        check("再点球 → 小窗又打开", pg.evaluate(GEO_JS)["floatPanel"], "panel")
        pg.click("#agent_float_home")
        wait_tab(pg, "创作助手")
        wait_flag(pg, "() => { const d = document.querySelector('#agent_desk');"
                       " return !!d && d.getBoundingClientRect().width > 0; }")
        pg.wait_for_timeout(600)
        back = pg.evaluate(GEO_JS)
        check("小窗 → 回助手（面板可见）", back["deskVis"], "deskVis=%s" % back["deskVis"])
        check("小窗 → 侧栏又隐藏", not back["sidebar"], "sidebar=%s" % back["sidebar"])
        check("小窗 → 球与小窗都隐藏",
              not back["floatVis"] and not back["floatPanel"],
              "float=%s panel=%s" % (back["floatVis"], back["floatPanel"]))

        # 4) 再从 🛠 进手动页，侧栏「风格渲染」→ 球 → 回助手
        pg.click("#agent_manual")
        wait_tab(pg, "创作工坊")
        pg.wait_for_timeout(700)
        pg.click(".nav-style")
        wait_tab(pg, "风格渲染")
        pg.wait_for_timeout(900)
        style_page = pg.evaluate(GEO_JS)
        check("风格渲染页悬浮球可见", style_page["floatVis"], "float=%s" % style_page["floatVis"])
        style_txt = pg.evaluate(PAGE_JS)
        check("风格渲染页主链路在",
              all(w in style_txt["text"] for w in ("上传图片", "选择风格", "🎨 开始生成", "💾 保存图片")),
              style_txt["text"][:120])
        check("风格渲染页只有一个「新建风格」折叠",
              "新建风格（保存到风格库）" in style_txt["text"]
              and "我的风格创作" not in style_txt["text"],
              style_txt["text"][:120])
        check("风格渲染页无「结果反哺 / 子风格」",
              "结果反哺" not in style_txt["text"] and "子风格" not in style_txt["text"],
              style_txt["text"][:120])
        pg.click("#agent_float")
        wait_flag(pg, "() => { const p = document.querySelector('#agent_float_panel');"
                       " return !!p && (p.offsetWidth || p.offsetHeight); }")
        pg.wait_for_timeout(300)
        check("风格渲染页点球 → 小窗打开", pg.evaluate(GEO_JS)["floatPanel"], "panel")
        # 空输入点「发过去 →」：走同一条发送链（_on_chat 对空串原样返回，不出网不落文件）
        pg.click("#agent_float_send")
        wait_tab(pg, "创作助手")
        pg.wait_for_timeout(900)
        sent = pg.evaluate(GEO_JS)
        check("小窗「发过去」→ 回助手且小窗收起",
              sent["deskVis"] and not sent["floatPanel"] and not sent["sidebar"],
              "desk=%s panel=%s sb=%s" % (sent["deskVis"], sent["floatPanel"], sent["sidebar"]))
        check("空输入不乱发消息", sent["chatInput"] == "", repr(sent["chatInput"])[:40])

        # 5) 进手动页 →「← 回到创作助手」
        pg.click("#agent_manual")
        wait_tab(pg, "创作工坊")
        pg.wait_for_timeout(700)
        pg.click(".nav-color")
        wait_tab(pg, "智能调色")
        pg.wait_for_timeout(900)
        check("智能调色页悬浮球可见", pg.evaluate(GEO_JS)["floatVis"], "float")
        color_txt = pg.evaluate(PAGE_JS)
        check("智能调色页主链路完整",
              all(w in color_txt["text"] for w in ("开始处理", "一键 AI 自动调色", "💾 保存图片")),
              color_txt["text"][:120])
        pg.evaluate("""() => { const b = Array.from(document.querySelectorAll('.back-to-agent'))
            .find(x => x.offsetWidth); if (b) b.click(); }""")
        wait_tab(pg, "创作助手")
        pg.wait_for_timeout(700)
        adv_back = pg.evaluate(GEO_JS)
        check("手动页 ← 回到创作助手", adv_back["deskVis"], "deskVis=%s" % adv_back["deskVis"])
        check("手动页返回后侧栏隐藏", not adv_back["sidebar"], "sidebar=%s" % adv_back["sidebar"])

        # 6) 进手动页 → 资产库 → 球 → 回助手
        pg.click("#agent_manual")
        wait_tab(pg, "创作工坊")
        pg.wait_for_timeout(700)
        pg.click(".nav-style")
        wait_tab(pg, "风格渲染")
        pg.wait_for_timeout(700)
        navs = pg.query_selector_all(".sidebar-nav")
        check("3 个资产库入口", len(navs) == 3, str(len(navs)))

        # 6b) 137：元素角色库「🌐 联网找图」面板（只开面板，不点搜索，避免 e2e 真联网）
        web_js = """() => {
          const v = id => { const el = document.querySelector('#' + id);
            if (!el) return false; const r = el.getBoundingClientRect();
            return !!(r.width || r.height) && getComputedStyle(el).display !== 'none'; };
          return {
            elemView: v('elem_browser_view'), btn: v('elem_web_btn'),
            panel: v('elem_web_panel'), query: v('elem_web_query'),
            go: v('elem_web_go'), save: v('elem_web_save'),
            overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          };
        }"""
        navs[1].click()
        wait_flag(pg, "() => { const el = document.querySelector('#elem_browser_view');"
                      " return !!el && (el.offsetWidth || el.offsetHeight); }")
        pg.wait_for_timeout(800)
        elem_page = pg.evaluate(web_js)
        check("137 元素角色库页打开", elem_page["elemView"], "elemView=%s" % elem_page["elemView"])
        check("137 页头有「🌐 联网找图」", elem_page["btn"], "btn=%s" % elem_page["btn"])
        check("137 面板默认收起", not elem_page["panel"], "panel=%s" % elem_page["panel"])
        pg.click("#elem_web_btn")
        wait_flag(pg, "() => { const el = document.querySelector('#elem_web_panel');"
                      " return !!el && (el.offsetWidth || el.offsetHeight); }")
        pg.wait_for_timeout(900)
        web_open = pg.evaluate(web_js)
        if shots:
            pg.screenshot(path=os.path.join(shots, "03b_elem_web_panel.png"))
        check("137 点开面板 → 关键词 / 搜索 / 保存都在",
              web_open["panel"] and web_open["query"] and web_open["go"] and web_open["save"],
              str(web_open))
        check("137 面板打开无横向溢出", web_open["overflow"] == 0,
              "overflow=%s" % web_open["overflow"])
        pg.click("#elem_web_close")
        wait_flag(pg, "() => { const el = document.querySelector('#elem_web_panel');"
                      " return !el || !(el.offsetWidth || el.offsetHeight); }")
        pg.wait_for_timeout(500)
        check("137 「收起」后面板消失", not pg.evaluate(web_js)["panel"], "panel")
        navs[0].click()
        wait_flag(pg, "() => { const v = document.querySelector('#style_browser_view');"
                       " return !!v && (v.offsetWidth || v.offsetHeight); }")
        pg.wait_for_timeout(600)
        lib = pg.evaluate(GEO_JS)
        if shots:
            pg.screenshot(path=os.path.join(shots, "03_library.png"))
        check("资产库（风格库）打开", lib["styleBrowser"], "styleBrowser=%s" % lib["styleBrowser"])
        check("资产库悬浮球可见", lib["floatVis"], "float=%s" % lib["floatVis"])
        pg.click("#agent_float")
        wait_flag(pg, "() => { const p = document.querySelector('#agent_float_panel');"
                       " return !!p && (p.offsetWidth || p.offsetHeight); }")
        pg.wait_for_timeout(300)
        check("资产库点球 → 小窗打开", pg.evaluate(GEO_JS)["floatPanel"], "panel")
        pg.click("#agent_float_home")
        wait_tab(pg, "创作助手")
        wait_flag(pg, "() => { const v = document.querySelector('#style_browser_view');"
                       " return !v || !(v.offsetWidth || v.offsetHeight); }")
        pg.wait_for_timeout(600)
        lib_back = pg.evaluate(GEO_JS)
        if shots:
            pg.screenshot(path=os.path.join(shots, "04_back_from_lib.png"))
        check("资产库经小窗回助手", lib_back["deskVis"], "deskVis=%s" % lib_back["deskVis"])
        check("资产库视图退场", not lib_back["styleBrowser"], "styleBrowser=%s" % lib_back["styleBrowser"])

        # 9c) 138：切演练模式发一句「帮我找图入库」→ 助手回「演练模式不联网」引导（不出网、不花钱）
        pg.click("#agent_mode")
        wait_flag(pg, "() => { const b = document.querySelector('#agent_mode');"
                      " return !!b && b.innerText.indexOf('演练模式') >= 0; }")
        pg.fill("#agent_chat_in textarea",
                "帮我收集一下网络热门梗图永雏塔菲的一些形象图放到元素角色库里")
        pg.click("#agent_send")
        wait_flag(pg, "() => document.body.innerText.indexOf('演练模式不联网') >= 0", timeout=30000)
        pg.wait_for_timeout(700)
        collect_js = """() => {
          const txt = document.body.innerText;
          const d = document.querySelector('#agent_desk');
          return {
            mockReply: txt.indexOf('演练模式不联网') >= 0,
            hasManualEntry: txt.indexOf('联网找图') >= 0,
            busy: !!d && d.classList.contains('ag-busy'),
            bubble: !!document.querySelector('#agent_desk .ag-thinking'),
            overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          };
        }"""
        collect_page = pg.evaluate(collect_js)
        if shots:
            pg.screenshot(path=os.path.join(shots, "04b_collect_mock.png"))
        check("138 演练模式找图 → 回「演练模式不联网」", collect_page["mockReply"], "reply")
        check("138 回复里给手动入口", collect_page["hasManualEntry"], "manual")
        check("134 真发送后自动回到静息态",
              not collect_page["busy"] and not collect_page["bubble"],
              "busy=%s bubble=%s" % (collect_page["busy"], collect_page["bubble"]))
        check("138 找图回复后无横向溢出", collect_page["overflow"] == 0,
              "overflow=%s" % collect_page["overflow"])
        pg.click("#agent_mode")
        wait_flag(pg, "() => { const b = document.querySelector('#agent_mode');"
                      " return !!b && b.innerText.indexOf('真实模式') >= 0; }")

        # 8) 全程
        last = pg.evaluate(GEO_JS)
        check("全程无横向溢出", last["docOverflow"] == 0, "overflow=%s" % last["docOverflow"])
        check("全程无断图", last["brokenImgs"] == 0, "broken=%s" % last["brokenImgs"])
        check("全程无 pageerror", len(errors) == 0, "; ".join(errors[:3]))

        # 7) 606×695
        narrow = ctx.new_page()
        narrow.set_viewport_size({"width": 606, "height": 695})
        narrow.goto(args.url, wait_until="domcontentloaded")
        narrow.wait_for_selector("#agent_desk", timeout=30000)
        narrow.wait_for_timeout(2600)
        small = narrow.evaluate(GEO_JS)
        if shots:
            narrow.screenshot(path=os.path.join(shots, "05_narrow.png"))
        check("606 无横向溢出", small["docOverflow"] == 0, "overflow=%s" % small["docOverflow"])
        check("606 面板可见", small["deskVis"], str(small["desk"]))
        check("606 左栏细节调试隐藏", not small["tuneVisible"], "tune=%s" % small["tuneVisible"])
        # 134：606 宽下 busy 态也不能把页面撑出横向滚动
        narrow.evaluate("() => window.__studioAgentBusyEnter && window.__studioAgentBusyEnter('正在想…')")
        narrow.wait_for_timeout(300)
        small_busy = narrow.evaluate(GEO_JS)
        if shots:
            narrow.screenshot(path=os.path.join(shots, "05b_narrow_busy.png"))
        check("606 busy 态无横向溢出", small_busy["docOverflow"] == 0,
              "overflow=%s" % small_busy["docOverflow"])
        narrow.evaluate("() => window.__studioAgentBusyExit && window.__studioAgentBusyExit()")
        narrow.wait_for_timeout(200)
        narrow.click("#agent_manual")
        wait_tab(narrow, "创作工坊")
        narrow.wait_for_timeout(900)
        small_manual = narrow.evaluate(GEO_JS)
        if shots:
            narrow.screenshot(path=os.path.join(shots, "06_narrow_manual.png"))
        check("606 手动页悬浮球可见", small_manual["floatVis"], "float=%s" % small_manual["floatVis"])
        check("606 手动页无横向溢出", small_manual["docOverflow"] == 0,
              "overflow=%s" % small_manual["docOverflow"])
        small_studio = narrow.evaluate(PAGE_JS)
        check("606 创作工坊单页控件都在",
              all(small_studio["ids"][k] for k in ("studio_role", "studio_preview_btn",
                                                   "studio_save_btn", "studio_send_btn")),
              str(small_studio["ids"]))
        check("606 创作工坊单页无横向溢出", small_studio["docOverflow"] == 0,
              "overflow=%s" % small_studio["docOverflow"])
        narrow.click("#agent_float")
        wait_flag(narrow, "() => { const p = document.querySelector('#agent_float_panel');"
                          " return !!p && (p.offsetWidth || p.offsetHeight); }")
        narrow.wait_for_timeout(600)
        small_panel = narrow.evaluate(GEO_JS)
        if shots:
            narrow.screenshot(path=os.path.join(shots, "07_narrow_float.png"))
        check("606 手动页小窗可打开", small_panel["floatPanel"], str(small_panel["floatPanelRect"]))
        check("606 小窗无横向溢出", small_panel["docOverflow"] == 0,
              "overflow=%s" % small_panel["docOverflow"])
        br.close()

    bad = 0
    for name, ok, detail in results:
        print(("  PASS  " if ok else "  FAIL  ") + name + ("  [" + detail + "]" if detail and not ok else ""))
        if not ok:
            bad += 1
    print("SMOKE %s  (%d/%d passed)" % ("PASS" if bad == 0 else "FAIL", len(results) - bad, len(results)))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
