"""130 号（v83-2）：创作助手左栏「细节调试」清单 + 三个按项跳转。"""

from __future__ import annotations

import unittest
from pathlib import Path

import gradio as gr

from agent import ui

ROOT = Path(__file__).resolve().parent.parent
APP_SRC = (ROOT / "app.py").read_text(encoding="utf-8")
UI_SRC = (ROOT / "agent" / "ui.py").read_text(encoding="utf-8")

FULL_STATE = {
    "intent": {
        "scenario": "style",
        "style": "水彩",
        "shots": 3,
        "aspect": "16:9",
    },
    "style": "水彩",
    "hards": ["不改脸", "不加字"],
    "shots": [{"caption": "字幕：外卖到了"}, {"caption": "字幕：第二张"}],
    "lore": {"captions": ["梗文案"]},
    "concept": {"title": "机械打工犬"},
}


class TuneBoxRenderTest(unittest.TestCase):
    def test_empty_state(self):
        html = ui.render_tune_box({})
        self.assertIn(ui.TUNE_EMPTY, html)
        self.assertIn("ag-tune-empty", html)
        self.assertNotIn("ag-tune-row", html)
        self.assertNotIn("None", html)

    def test_full_state_six_rows(self):
        html = ui.render_tune_box(FULL_STATE)
        for key in ("场景", "风格", "数量·画幅", "硬要求", "字幕", "创意"):
            self.assertIn(f">{key}</span>", html)
        self.assertIn("风格化", html)
        self.assertIn("水彩", html)
        self.assertIn("2 张 · 16:9", html)
        self.assertIn("不改脸、不加字", html)
        self.assertIn("字幕：外卖到了", html)
        self.assertIn("机械打工犬", html)
        self.assertEqual(html.count("ag-tune-row"), 6)

    def test_rows_capped_at_six(self):
        state = dict(FULL_STATE)
        state["intent"] = dict(FULL_STATE["intent"], scenario="meme")
        html = ui.render_tune_box(state)
        self.assertLessEqual(html.count("ag-tune-row"), 6)

    def test_escaping(self):
        html = ui.render_tune_box({"style": "<script>alert(1)</script>"})
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_bad_data_never_raises(self):
        for bad in (None, 1, "x", [], {"intent": "x"}, {"intent": {"scenario": None, "shots": "abc"}},
                    {"hards": "不改脸"}, {"shots": [None, 1, {"caption": 2}]},
                    {"lore": {"captions": "x"}}, {"concept": "x"}):
            html = ui.render_tune_box(bad)
            self.assertIsInstance(html, str)
            self.assertNotIn("None", html)

    def test_caption_from_lore_when_no_shots(self):
        html = ui.render_tune_box({"lore": {"captions": ["梗文案"]}})
        self.assertIn("梗文案", html)
        self.assertIn("字幕", html)


class TuneWiringTest(unittest.TestCase):
    def test_build_tab_keys(self):
        with gr.Blocks():
            parts = ui.build_agent_tab()
        for key in ("tune_box", "tune_go_style", "tune_go_img", "tune_go_more"):
            self.assertIn(key, parts)

    def test_source_markers(self):
        self.assertIn('elem_id="agent_tune_box"', UI_SRC)
        self.assertIn('elem_id="agent_tune_title"', UI_SRC)
        self.assertIn("render_tune_box", UI_SRC)
        for name in ("tune_go_style", "tune_go_img", "tune_go_more"):
            self.assertIn(f'"{name}"', APP_SRC)
            self.assertIn(f'_agent_panel["{name}"].click', APP_SRC)

    def test_chat_returns_tune_box_last(self):
        # 走真链路会建 AgentRuntime，这里换到临时目录，避免往项目 runs/ outputs/ 里落文件
        import tempfile
        from unittest.mock import patch

        from agent.runtime import AgentRuntime

        with tempfile.TemporaryDirectory() as tmp:
            def factory(**kwargs):
                return AgentRuntime(
                    runs_root=Path(tmp) / "runs",
                    outputs_dir=Path(tmp) / "outputs",
                    mock=True,
                )

            with patch("agent.ui.AgentRuntime", side_effect=factory):
                out = ui._on_chat("做一张水彩头像", [], "风格化", True, None, {})

        self.assertEqual(len(out), 11)
        self.assertIsInstance(out[10], str)
        self.assertIn("ag-tune", out[10])
        # state 与清单在同一个返回里：出了方案，清单必须已经不是空态
        self.assertIn("ag-tune-row", out[10])

    def test_chat_outputs_bound_with_tune_box(self):
        with gr.Blocks() as demo:
            parts = ui.build_agent_tab()
        owners = []
        for dep in demo.fns.values():
            outs = list(getattr(dep, "outputs", None) or [])
            if parts["tune_box"] in outs:
                owners.append(dep)
        # 发送/回车、确认、3 个 chip、就按这个做、新对话 至少 8 条绑定会刷新清单
        self.assertGreaterEqual(len(owners), 8)


if __name__ == "__main__":
    unittest.main()
