"""v85-134：助手等待反馈（藏原生 processing 浮层 + 自己的「正在想…」气泡）。零联网。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import gradio as gr
gr.Blocks.launch = lambda *a, **k: None

import app
from agent import ui as agent_ui


class TestAgentBusyCssV85(unittest.TestCase):
    """AGENT_CSS 里要有藏浮层 + busy 态 + 思考气泡的规则。"""

    def test_status_tracker_hidden(self):
        css = agent_ui.AGENT_CSS
        self.assertIn('[data-testid="status-tracker"]', css)
        self.assertIn(".wrap.generating", css)
        self.assertIn(".eta-bar", css)

    def test_busy_class_rules(self):
        css = agent_ui.AGENT_CSS
        self.assertIn("#agent_desk.ag-busy", css)
        self.assertIn("#agent_desk.ag-busy #agent_empty", css)
        self.assertIn("#agent_desk.ag-busy #agent_send", css)

    def test_thinking_bubble_rules(self):
        css = agent_ui.AGENT_CSS
        self.assertIn(".ag-thinking", css)
        self.assertIn("agBlink", css)

    def test_rules_scoped_to_agent_desk(self):
        """只限助手面板，手动三 Tab 的原生 processing 不动。"""
        css = agent_ui.AGENT_CSS
        idx = css.index('[data-testid="status-tracker"]')
        seg = css[max(0, idx - 120):idx + 60]
        self.assertIn("#agent_desk", seg)


class TestAgentBusyJsV85(unittest.TestCase):
    """AGENT_BUSY_JS：事件委托进 busy、观察对话区退 busy。"""

    def test_constant_exists(self):
        self.assertTrue(isinstance(app.AGENT_BUSY_JS, str))
        js = app.AGENT_BUSY_JS
        for token in (
            "ag-busy",
            "#agent_send",
            "#agent_float_send",
            "#chat_go",
            "agent_chat_col",
            "agent_chat_log",
            "MutationObserver",
            "ag-thinking",
        ):
            self.assertIn(token, js)

    def test_guard_and_no_script_tag(self):
        js = app.AGENT_BUSY_JS
        self.assertIn("__studioAgentBusy", js)
        self.assertNotIn("<script>", js)

    def test_mounted_with_js_on_load(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn("js_on_load=AGENT_BUSY_JS", src)
        self.assertIn('elem_id="agent_busy_boot"', src)

    def test_chat_enter_kept(self):
        self.assertIn("__studioChatEnter", app.CHAT_ENTER_JS)
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn("js_on_load=CHAT_ENTER_JS", src)

    def test_no_placeholder_hack(self):
        """不要改 placeholder / 抢焦点。"""
        js = app.AGENT_BUSY_JS
        self.assertNotIn("placeholder", js)
        self.assertNotIn(".focus()", js)

    def test_ignores_status_tracker_ticks(self):
        """豆包 v85 验收修：Gradio 排队计时浮层（status-tracker）在 #agent_chat_log 里每 100ms 跳一次，
        不能被当成「回复到了」——否则真实请求 5–90 秒时忙碌态 0.3 秒就退。"""
        js = app.AGENT_BUSY_JS
        self.assertIn("isRealReply", js)
        self.assertIn("onlyTracker", js)
        self.assertIn('[data-testid="status-tracker"]', js)
        self.assertIn("if (!isRealReply(muts)) return;", js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
