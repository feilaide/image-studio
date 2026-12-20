"""整站冒烟脚本（e2e smoke）——需要先启动工作台，再用 Playwright 走一遍关键动线。

用法：
    py app.py                       # 另开一个窗口，先把工作台跑起来（默认 7860）
    py e2e_smoke.py                 # 默认探测 http://127.0.0.1:7860/
    py e2e_smoke.py --url http://127.0.0.1:7865/
    py e2e_smoke.py --shots out_dir # 额外保存关键截图

检查项（任意一项 FAIL 则退出码 1）：
    1. 首次进站自动打开创作助手对话层（3 条体验脚本、hero 文案）
    2. 关闭后底部命令条可见（520 宽、水平居中）
    3. 侧栏「风格数 / 元素数」是实值（不再是 “-”）
    4. Gradio 原生 footer 已隐藏（不再从命令条右侧露出）
    5. 3 个模块入口 + 3 个资产库入口切换正确、返回后资产库退场
    6. 顶部 3 个快捷入口（风格头像 / 梗图 / 多格海报）切到对应 Tab
    7. 全程：无 pageerror、无横向溢出、无断图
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
    return {x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.width), h: Math.round(b.height), cx: Math.round(b.x + b.width / 2)}; };
  const f = q('footer');
  return {
    docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    desk: r(q('#agent_desk')), deskVis: vis(q('#agent_desk')),
    fab: r(q('#agent_fab')), fabVis: vis(q('#agent_fab')),
    chips: Array.from(document.querySelectorAll('#agent_chips button')).map(b => b.innerText.trim()),
    hero: (q('#agent_empty') ? q('#agent_empty').innerText : ''),
    styleCount: (q('#nav-style-count') || {}).textContent || '',
    elemCount: (q('#nav-elem-count') || {}).textContent || '',
    footerDisplay: f ? getComputedStyle(f).display : 'no-footer',
    brokenImgs: Array.from(document.querySelectorAll('img')).filter(i => vis(i) && i.complete && i.naturalWidth === 0).length,
  };
}"""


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
            pg.screenshot(path=os.path.join(shots, "01_first_visit.png"))
        check("首次进站自动打开对话层", first["deskVis"] and first["desk"] and first["desk"]["w"] > 600, str(first["desk"]))
        check("3 条体验脚本", len(first["chips"]) == 3 and "今天想创作点什么" in first["hero"], str(first["chips"]))
        check("首屏无横向溢出", first["docOverflow"] == 0, "overflow=%s" % first["docOverflow"])

        pg.click("#agent_close")
        pg.wait_for_timeout(900)
        closed = pg.evaluate(GEO_JS)
        if shots:
            pg.screenshot(path=os.path.join(shots, "02_after_close.png"))
        fab = closed["fab"] or {}
        check("关闭后底部命令条可见且居中(520)", closed["fabVis"] and fab.get("w") == 520 and abs(fab.get("cx", 0) - 720) <= 2, str(fab))
        check("侧栏 风格数/元素数 为实值", closed["styleCount"].strip().isdigit() and closed["elemCount"].strip().isdigit(),
              "风格数=%s 元素数=%s" % (closed["styleCount"], closed["elemCount"]))
        check("Gradio 原生 footer 已隐藏", closed["footerDisplay"] == "none", closed["footerDisplay"])

        # 3 个模块页
        for sel, tab in ((".nav-style", "风格渲染"), (".nav-studio", "创作工坊"), (".nav-color", "智能调色")):
            pg.click(sel)
            pg.wait_for_timeout(1100)
            cur = pg.evaluate("() => document.querySelector('#main_tabs [role=tab][aria-selected=true]')?.innerText?.trim()")
            check("模块入口 → %s" % tab, cur == tab, str(cur))

        # 3 个资产库 + 返回
        navs = pg.query_selector_all(".sidebar-nav")
        check("3 个资产库入口", len(navs) == 3, str(len(navs)))
        for i, (cls, name) in enumerate((("show-style", "风格库"), ("show-elem", "元素角色库"), ("show-works", "作品库"))):
            pg.query_selector_all(".sidebar-nav")[i].click()
            pg.wait_for_timeout(1100)
            sw = pg.evaluate("() => (document.querySelector('#view_switcher') || {}).className || ''")
            check("资产库 → %s" % name, cls in sw, sw[-40:])
        pg.click(".nav-color")
        pg.wait_for_timeout(1000)
        sw = pg.evaluate("() => (document.querySelector('#view_switcher') || {}).className || ''")
        check("点回智能调色后资产库退场", not any(c in sw for c in ("show-style", "show-elem", "show-works")), sw[-40:])

        # 顶部 3 个快捷入口
        for label, tab in (("风格头像", "风格渲染"), ("梗图", "创作工坊"), ("多格海报", "创作工坊")):
            pg.locator("button", has_text=label).first.click()
            pg.wait_for_timeout(1100)
            cur = pg.evaluate("() => document.querySelector('#main_tabs [role=tab][aria-selected=true]')?.innerText?.trim()")
            check("快捷入口「%s」→ %s" % (label, tab), cur == tab, str(cur))

        last = pg.evaluate(GEO_JS)
        if shots:
            pg.screenshot(path=os.path.join(shots, "03_end.png"))
        check("全程无横向溢出", last["docOverflow"] == 0, "overflow=%s" % last["docOverflow"])
        check("全程无断图", last["brokenImgs"] == 0, "broken=%s" % last["brokenImgs"])
        check("全程无 pageerror", len(errors) == 0, "; ".join(errors[:3]))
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