"""整站冒烟脚本（e2e smoke）——需要先启动工作台，再用 Playwright 走一遍关键动线。

用法：
    py app.py                       # 另开一个窗口，先把工作台跑起来（默认 7860）
    py e2e_smoke.py                 # 默认探测 http://127.0.0.1:7860/
    py e2e_smoke.py --url http://127.0.0.1:7865/
    py e2e_smoke.py --shots out_dir # 额外保存关键截图

v82（124 号）：首屏就是创作助手（主区第一个 Tab 内嵌面板），不再有浮层 / 命令条 / 快捷入口。

检查项（任意一项 FAIL 则退出码 1）：
    1. 打开即见 #agent_desk（在主区里、宽 ≥ 900），空态含「今天想创作点什么」，chips 恰好 3 个
    2. DOM 里没有 #agent_fab / #agent_zoom / #agent_close / .quick_start_row
    3. 侧栏 .module-nav.active 是 nav-agent（文案「创作助手」）
    4. 侧栏三个模块入口切换正确，点回 .nav-agent 回到创作助手且面板仍可见
    5. 3 个资产库入口切换正确，点 .nav-agent 后资产库退场
    6. ⚙ 打开 / 关闭右侧参数抽屉
    7. 全程：无 pageerror、无横向溢出、无断图；首屏无整页纵向滚动
    8. 606×695 视口：无横向溢出、面板仍可见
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
  const vis = el => !!el && (el.offsetWidth > 0 || el.offsetHeight > 0);
  const r = el => { if (!el) return null; const b = el.getBoundingClientRect();
    return {x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.width), h: Math.round(b.height),
            cx: Math.round(b.x + b.width / 2)}; };
  const nav = q('.module-nav.active');
  const tab = q('#main_tabs [role=tab][aria-selected=true]');
  return {
    docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    docScrollH: document.documentElement.scrollHeight,
    innerH: window.innerHeight,
    desk: r(q('#agent_desk')), deskVis: vis(q('#agent_desk')),
    chips: Array.from(document.querySelectorAll('#agent_chips button')).map(b => b.innerText.trim()),
    empty: (q('#agent_empty') ? q('#agent_empty').innerText : ''),
    activeNav: nav ? nav.innerText.trim() : '',
    activeNavCls: nav ? nav.className : '',
    activeTab: tab ? tab.innerText.trim() : '',
    hasFab: !!q('#agent_fab'), hasZoom: !!q('#agent_zoom'), hasClose: !!q('#agent_close'),
    hasQuick: !!q('.quick_start_row'),
    paramsVis: vis(q('#agent_params')),
    brokenImgs: Array.from(document.querySelectorAll('img')).filter(i => vis(i) && i.complete && i.naturalWidth === 0).length,
    viewCls: (q('#view_switcher') || {}).className || '',
  };
}"""


def wait_view(pg, cls, present=True, timeout=8000):
    """等 #view_switcher 的 class 出现/消失（Gradio 更新有延迟，固定 sleep 不稳）。"""
    expr = ("(c) => ((document.querySelector('#view_switcher')||{}).className||'').includes(c)"
            if present else
            "(c) => !((document.querySelector('#view_switcher')||{}).className||'').includes(c)")
    try:
        pg.wait_for_function(expr, arg=cls, timeout=timeout)
    except Exception:
        pass


def wait_tab(pg, name, timeout=8000):
    """等主区选中的 Tab 变成 name。"""
    expr = ("(n) => { const t = document.querySelector('#main_tabs [role=tab][aria-selected=true]');"
            " return !!t && t.innerText.trim() === n; }")
    try:
        pg.wait_for_function(expr, arg=name, timeout=timeout)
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
        if shots:
            pg.screenshot(path=os.path.join(shots, "01_home_agent.png"))
        desk = first["desk"] or {}
        check("首屏 #agent_desk 可见且在主区", first["deskVis"] and desk.get("x", 0) >= 290, str(desk))
        check("面板宽度 ≥ 900", desk.get("w", 0) >= 900, str(desk))
        check("空态文案 + 3 条 chips",
              "今天想创作点什么" in first["empty"] and len(first["chips"]) == 3,
              str(first["chips"]))
        check("侧栏默认高亮创作助手",
              first["activeNav"] == "创作助手" and "nav-agent" in first["activeNavCls"],
              first["activeNav"] + " / " + first["activeNavCls"])
        check("首屏无整页纵向滚动", first["docScrollH"] <= first["innerH"] + 2,
              "scrollH=%s innerH=%s" % (first["docScrollH"], first["innerH"]))
        check("首屏无横向溢出", first["docOverflow"] == 0, "overflow=%s" % first["docOverflow"])
        check("旧入口已删（fab/zoom/close/quick）",
              not (first["hasFab"] or first["hasZoom"] or first["hasClose"] or first["hasQuick"]),
              str({k: first[k] for k in ("hasFab", "hasZoom", "hasClose", "hasQuick")}))

        # 侧栏三大模块 → 回到创作助手
        for sel, tab in ((".nav-color", "智能调色"), (".nav-style", "风格渲染"), (".nav-studio", "创作工坊")):
            pg.click(sel)
            wait_tab(pg, tab)
            pg.wait_for_timeout(400)
            cur = pg.evaluate(GEO_JS)
            check("模块入口 → %s" % tab,
                  cur["activeTab"] == tab and tab in cur["activeNav"],
                  "%s / %s" % (cur["activeTab"], cur["activeNav"]))
        pg.click(".nav-agent")
        wait_tab(pg, "创作助手")
        pg.wait_for_timeout(400)
        back = pg.evaluate(GEO_JS)
        check("点回创作助手且面板可见",
              back["activeTab"] == "创作助手" and back["deskVis"],
              "%s / %s" % (back["activeTab"], back["deskVis"]))

        # 3 个资产库 + 返回
        navs = pg.query_selector_all(".sidebar-nav")
        check("3 个资产库入口", len(navs) == 3, str(len(navs)))
        for i, (cls, name) in enumerate((("show-style", "风格库"), ("show-elem", "元素角色库"), ("show-works", "作品库"))):
            pg.query_selector_all(".sidebar-nav")[i].click()
            wait_view(pg, cls)
            pg.wait_for_timeout(300)
            sw = pg.evaluate(GEO_JS)["viewCls"]
            check("资产库 → %s" % name, cls in sw, sw[-40:])
        pg.click(".nav-agent")
        wait_tab(pg, "创作助手")
        for cls in ("show-style", "show-elem", "show-works"):
            wait_view(pg, cls, present=False)
        sw = pg.evaluate(GEO_JS)["viewCls"]
        check("点回创作助手后资产库退场",
              not any(c in sw for c in ("show-style", "show-elem", "show-works")), sw[-40:])

        # ⚙ 抽屉
        pg.click("#agent_params_toggle")
        pg.wait_for_timeout(800)
        opened = pg.evaluate(GEO_JS)
        if shots:
            pg.screenshot(path=os.path.join(shots, "02_params.png"))
        check("⚙ 打开参数抽屉", opened["paramsVis"], str(opened["paramsVis"]))
        pg.click("#agent_params_close")
        pg.wait_for_timeout(800)
        check("参数抽屉可关闭", not pg.evaluate(GEO_JS)["paramsVis"])

        last = pg.evaluate(GEO_JS)
        if shots:
            pg.screenshot(path=os.path.join(shots, "03_end.png"))
        check("全程无横向溢出", last["docOverflow"] == 0, "overflow=%s" % last["docOverflow"])
        check("全程无断图", last["brokenImgs"] == 0, "broken=%s" % last["brokenImgs"])
        check("全程无 pageerror", len(errors) == 0, "; ".join(errors[:3]))

        # 窄屏
        pg.set_viewport_size({"width": 606, "height": 695})
        pg.wait_for_timeout(1200)
        small = pg.evaluate(GEO_JS)
        if shots:
            pg.screenshot(path=os.path.join(shots, "04_narrow.png"))
        check("606×695 无横向溢出", small["docOverflow"] == 0, "overflow=%s" % small["docOverflow"])
        check("606×695 面板仍可见", small["deskVis"], str(small["desk"]))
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
