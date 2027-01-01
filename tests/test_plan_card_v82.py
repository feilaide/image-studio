"""126 号：创作方案卡（HTML 卡片）单测。纯离线，不启浏览器。"""

from __future__ import annotations

import unittest

from agent import ui


def make_card(**overrides) -> dict:
    card = {
        "summary": "风格化｜风格：水彩｜1 张输入｜预算 ¥1.00 / 2 张｜画幅 1:1",
        "style": "水彩",
        "has_input": True,
        "aspect": "1:1",
        "steps": [
            {"id": "series", "title": "分镜", "detail": "→ 分3张：3 个画面"},
            {"id": "style", "title": "出图", "detail": "→ 风格：水彩（彻底）｜1 张输入｜1 张成品"},
            {"id": "critic", "title": "审图", "detail": "→ 3 维度评审"},
            {"id": "deliver", "title": "存库", "detail": "→ 保存 1 张到作品库"},
        ],
        "estimate": {"images": 2, "cost_cny": 0.24, "latency_s": (30, 120)},
        "budget": {"max_images": 2, "max_cost_cny": 1.0, "max_seconds": 180},
        "concept": {
            "route": "aesthetic",
            "title": "雨夜等单",
            "hook": "柴犬蹲在霓虹雨夜",
            "visual": "便利店门口，电量只剩 1%",
        },
        "lore": {"title": "异人之下 · 诸葛青", "points": ["平A先手"], "must_include": ["HUD 图标"]},
    }
    card.update(overrides)
    return card


class PlanCardTest(unittest.TestCase):
    def test_head_and_badges(self):
        html = ui.render_plan_card(make_card())
        self.assertIn('class="ag-card ag-plan"', html)
        self.assertIn("ag-pill-route", html)
        self.assertIn("美感大片", html)
        self.assertIn("2 张 · 1:1", html)
        self.assertIn("≈ ¥0.24 · 30–120 秒", html)

    def test_steps_whitelist_and_no_detail(self):
        html = ui.render_plan_card(make_card())
        steps = html[html.index("ag-steps"):html.index("ag-plan-foot")]
        for word in ("出图", "审图", "保存到作品库"):
            self.assertIn(word, steps)
        # 分镜步骤被白名单过滤掉（与出图合并），detail 一律不出现
        self.assertNotIn("分镜", steps)
        self.assertNotIn("→ 风格：水彩（彻底）", html)
        self.assertNotIn("3 维度评审", html)

    def test_blocks(self):
        html = ui.render_plan_card(make_card())
        self.assertIn("ag-plan-lore", html)
        self.assertIn("我理解的梗", html)
        self.assertIn("ag-lore-must", html)
        self.assertIn("ag-idea-title", html)
        self.assertIn("《雨夜等单》", html)
        self.assertIn("ag-plan-sum", html)
        self.assertIn("ag-plan-foot", html)
        self.assertIn("预算上限：最多 2 张 / ¥1.00 / 180 秒", html)
        self.assertIn("自己上传那张脸的参考图", html)

    def test_shots_and_escape(self):
        card = make_card(
            shots=[{"title": "封面", "visual": "<script>alert(1)</script>", "caption": "a<b"}]
        )
        html = ui.render_plan_card(card)
        self.assertIn("分镜（1 张）", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)
        self.assertIn("a&lt;b", html)

    def test_empty_and_dirty_card_never_raises(self):
        self.assertIn("ag-card", ui.render_plan_card({}))
        self.assertIn("ag-card", ui.render_plan_card(None))
        self.assertIn("ag-card", ui.render_plan_card({"steps": "不是列表", "estimate": None}))
        dirty = ui.render_plan_card({"lore": {"points": "x"}, "concept": 3, "latency_s": None})
        self.assertIn("ag-card", dirty)

    def test_render_plan_card_swallows_errors(self):
        class Boom(dict):
            def get(self, *_args, **_kwargs):
                raise RuntimeError("boom")

        self.assertEqual(ui.render_plan_card(Boom()), "")

    def test_plain_markdown_plan_still_works(self):
        # Composer 预览仍用 format_plan（Markdown），方案卡只替换对话气泡
        text = ui.format_plan(make_card())
        self.assertIn("**计划**", text)
        self.assertNotIn("ag-card", text)


if __name__ == "__main__":
    unittest.main()
