"""v31 视觉皮肤：蓝调黑主区 + 淡蓝侧栏 + 圆形头像。零联网。"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import gradio as gr
gr.Blocks.launch = lambda *a, **k: None

import app


class TestSkinV31(unittest.TestCase):

    def test_import_and_css_colors(self):
        self.assertIsNotNone(app.CUSTOM_CSS)
        for color in ("#F7F4EE", "#E1EEF9", "#3E8CC9", "avatar-box"):
            self.assertIn(color, app.CUSTOM_CSS)

    def test_sidebar_palette_in_css(self):
        for color in ("#D2E1F0", "#1E3A52", "#58748E"):
            self.assertIn(color, app.CUSTOM_CSS)

    def test_main_palette_in_css(self):
        for color in ("#FFFFFF", "#FCFAF5", "#E8E2D6", "#2E3A44", "#43A8BE"):
            self.assertIn(color, app.CUSTOM_CSS)

    def test_avatar_default_asset_exists(self):
        self.assertTrue(os.path.exists(os.path.join(ROOT, "assets", "logo_danta_wing_art.png")))

    def test_avatar_widget_present(self):
        self.assertTrue(hasattr(app, "avatar_img"))
        # Gradio 预处理好 value 后可能是 FileData/path 字典，只校验默认图文件名
        self.assertIn("logo_danta_wing_art.png", str(app.avatar_img.value))

    def test_old_dark_sidebar_gone(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertNotIn("#1f2544", src)
        self.assertNotIn("Logo 占位", src)
        self.assertNotIn("linear-gradient(180deg,#1f2544", src)

    def test_no_pricing_text(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        for w in ("免费额度", "计费", "¥", "元/次", "价格"):
            self.assertNotIn(w, src)

    def test_theme_tokens_applied(self):
        # 主题已压成奶油暖白（生成的主题 CSS 应包含页面底色），且旧紫色主按钮已移除
        css = app.THEME._get_theme_css().lower()
        self.assertIn("#f7f4ee", css)
        self.assertNotIn("#4f46e5", css)


class TestSidebarFixV32(unittest.TestCase):
    """v32：侧栏内的深色卡片必须被透明化，且规则要写在全局 .block 规则之后。"""

    def test_sidebar_fix_selectors_present(self):
        css = app.CUSTOM_CSS
        self.assertIn(".sidebar .block", css)
        self.assertIn(".sidebar button.sidebar-nav", css)
        self.assertIn("background:transparent", css)

    def test_fix_rule_after_global_block_rule(self):
        css = app.CUSTOM_CSS
        global_idx = css.index(".gr-accordion,.gr-box,.block")
        fix_idx = css.index(".sidebar .block,")
        self.assertGreater(fix_idx, global_idx, "侧栏透明规则必须位于全局 .block 规则之后")

    def test_no_inline_light_text_in_sidebar(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertNotIn("color:#9aa0b5", src)
        self.assertIn("color:#58748E", src)

    def test_avatar_rule_uses_img_only(self):
        css = app.CUSTOM_CSS
        self.assertIn(".avatar-box img{", css)
        self.assertIn("border-radius:50%", css)


class TestLabelFixV33(unittest.TestCase):
    """v33：字段标签必须透明底、浅色文字，且规则位于 CSS 末尾。"""

    def test_label_selectors_present(self):
        css = app.CUSTOM_CSS
        self.assertIn('[data-testid="block-info"]', css)
        self.assertIn('[data-testid="block-label"]', css)
        idx = css.index('[data-testid="block-info"]')
        self.assertIn("background:transparent", css[idx:idx + 400])

    def test_label_rule_at_end(self):
        css = app.CUSTOM_CSS
        label_idx = css.index('[data-testid="block-label"]')
        sidebar_idx = css.index(".sidebar .block,")
        # 标签规则必须位于侧栏透明规则之后（后续版本仍可在其后追加其它修复段）
        self.assertGreater(label_idx, sidebar_idx)

    def test_label_color(self):
        self.assertIn("color:var(--is-ink2)", app.CUSTOM_CSS)


class TestSliderFixV34(unittest.TestCase):
    """v34/v37：滑块轨道跟随主题线色、手柄品牌蓝、重置按钮无浅色描边。"""

    def _rule_block(self, selector):
        css = app.CUSTOM_CSS
        idx = css.index(selector)
        return css[idx:idx + 260]

    def test_track_warm(self):
        block = self._rule_block("::-webkit-slider-runnable-track")
        self.assertIn("background:var(--is-line)", block)

    def test_thumb_brand_blue(self):
        block = self._rule_block("::-webkit-slider-thumb")
        self.assertIn("background:#3E8CC9", block)

    def test_reset_button_transparent_border(self):
        block = self._rule_block(".reset-button")
        self.assertIn("border-color:transparent", block)

    def test_range_appearance_cleared(self):
        self.assertIn('-webkit-appearance:none', app.CUSTOM_CSS)


class TestNavV35(unittest.TestCase):
    """v35：三大模块一级导航移入侧栏，主区 Tab 条隐藏 + 高亮同步。"""

    def test_tab_wrapper_hidden(self):
        self.assertIn("#main_tabs > .tab-wrapper{display:none", app.CUSTOM_CSS)

    def test_module_nav_rules(self):
        css = app.CUSTOM_CSS
        self.assertIn(".sidebar button.module-nav{", css)
        active = css[css.index(".sidebar button.module-nav.active{"):][:400]
        self.assertIn("linear-gradient(135deg,#3E8CC9,#43A8BE)", active)

    def test_three_icons_have_mask(self):
        css = app.CUSTOM_CSS
        for cls in ("nav-color", "nav-style", "nav-studio"):
            seg = css[css.index(".sidebar button." + cls + "::before{"):][:120]
            self.assertIn('mask:url("data:image/svg+xml', seg)

    def test_nav_buttons_and_bindings(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        for name in ("nav_color_btn", "nav_render_btn", "nav_studio_btn"):
            self.assertIn(name, src)
        for target in ("color", "style", "studio"):
            # v49：跳转时同时清掉 view_switcher 上的 show-style/show-elem
            self.assertIn(f'gr.update(selected="{target}"), gr.update(elem_classes=[])', src)
            self.assertIn("outputs=[main_tabs, view_switcher]", src)

    def test_nav_sync_js_mounted(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn("NAV_SYNC_JS", src)
        # Gradio 6 不执行 gr.HTML 内联 <script>，必须以 js_on_load 挂载
        self.assertIn("js_on_load=NAV_SYNC_JS", src)
        self.assertNotIn("<script>", app.NAV_SYNC_JS)
        self.assertIn("MutationObserver", app.NAV_SYNC_JS)
        # 按模块名匹配，避免误命中创作工坊子步骤
        self.assertIn("nav-color", app.NAV_SYNC_JS)

    def test_asset_entries_kept(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn("🎨 风格库", src)
        self.assertIn("🎭 元素角色库", src)


class TestDropdownFixV36(unittest.TestCase):
    """v36：下拉弹出层深底浅字，选项可读，高亮用品牌蓝半透明。"""

    def _rule(self, selector, span=300):
        css = app.CUSTOM_CSS
        idx = css.index(selector)
        return css[idx:idx + span]

    def test_options_panel_dark(self):
        rule = self._rule("div.options{")
        self.assertIn("background:var(--is-input)", rule)

    def test_option_list_transparent(self):
        self.assertIn("ul.option-list{background:transparent", app.CUSTOM_CSS)

    def test_item_text_ink(self):
        rule = self._rule("li.item{")
        self.assertIn("color:var(--is-ink)", rule)

    def test_item_highlight(self):
        rule = self._rule("li.item:hover,")
        for sel in ("li.item:hover", "li.item.active", "li.item.selected"):
            self.assertIn(sel, rule)
        self.assertIn("rgba(62,140,201,.20)", rule)

    def test_selected_check_mark_accent(self):
        self.assertIn("li.item.selected span{color:var(--is-accent)", app.CUSTOM_CSS)

    def test_new_rule_is_later_than_old(self):
        # 旧规则 ul.options 仍保留（不改已有规则），新规则 div.options 必须位于其后才生效
        css = app.CUSTOM_CSS
        self.assertGreater(css.index("div.options{"), css.index("ul.options{"))


class TestThemeWarmV37(unittest.TestCase):
    """v37：主区换成奶油暖白，深色写死值全部清除，侧栏保持不变。"""

    def test_warm_palette_present(self):
        css = app.CUSTOM_CSS
        for color in ("#F7F4EE", "#FFFFFF", "#FCFAF5", "#E8E2D6", "#2E3A44"):
            self.assertIn(color, css)

    def test_old_dark_main_gone(self):
        css = app.CUSTOM_CSS
        for color in ("#0B1218", "#152028", "#10181E", "#131C22"):
            self.assertNotIn(color, css)

    def test_sidebar_palette_kept(self):
        css = app.CUSTOM_CSS
        for color in ("#E1EEF9", "#D2E1F0", "#1E3A52"):
            self.assertIn(color, css)

    def test_empty_upload_dashed(self):
        css = app.CUSTOM_CSS
        seg = css[css.index("v37：奶油暖白收尾"):]
        idx = seg.index(".upload-container{")
        self.assertIn("border:1px dashed var(--is-line2)", seg[idx:idx + 200])

    def test_hardcoded_label_and_track_gone(self):
        css = app.CUSTOM_CSS
        self.assertNotIn("#C7D2E2", css)
        self.assertNotIn("#29343D", css)

    def test_theme_is_warm(self):
        css = app.THEME._get_theme_css().lower()
        for color in ("#f7f4ee", "#ffffff", "#2e3a44"):
            self.assertIn(color, css)


if __name__ == "__main__":
    unittest.main(verbosity=2)
