"""118 号：意图保真 + 梗图概念以梗卡为准（F3/F4/F5/F6）。

全部离线：mock=True / fake chat_fn / monkeypatch，不真调 API。
"""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from agent import director, ideator, promptsmith, researcher, ui
from agent.contracts import Brief


def lore_card(text: str = "诸葛青 异人之下") -> dict:
    return researcher.research(text, mock=True)


class IntentRawTest(unittest.TestCase):
    """§1：Intent 保留用户原话。"""

    def test_rules_keep_raw(self):
        text = "做一张水彩头像"
        intent = director.parse_intent(text, has_input=True, mock=True)
        self.assertEqual(intent.raw, text)

    def test_json_keep_raw(self):
        intent = director.intent_from_json(
            {"action": "create", "scenario": "create", "goal": "画只柯基"}, "画只柯基"
        )
        self.assertEqual(intent.raw, "画只柯基")

    def test_raw_to_dict(self):
        intent = director.intent_from_rules("来张梗图")
        self.assertIn("raw", intent.to_dict())
        self.assertEqual(intent.to_dict()["raw"], "来张梗图")


class MemeRouteForceTest(unittest.TestCase):
    """§2：梗图请求的 route 强制 meme；用户明说不要梗则尊重。"""

    def _payload(self, **overrides) -> dict:
        data = {
            "action": "create",
            "scenario": "meme",
            "goal": "被诸葛青打到神志不清",
            "concept": {
                "title": "被风卷上天",
                "hook": "被平A先手打到仰视帅脸",
                "visual": "被龙卷风卷上天仰视帅脸",
            },
        }
        data.update(overrides)
        return data

    def test_meme_route_forced(self):
        intent = director.intent_from_json(self._payload(), "来张诸葛青的梗图")
        self.assertEqual(intent.scenario, "meme")
        self.assertEqual(intent.concept["route"], "meme")
        self.assertEqual(intent.concept["meme_source"], "subject")

    def test_no_meme_words_respected(self):
        intent = director.intent_from_json(
            self._payload(), "来张正经帅图，不玩梗"
        )
        self.assertEqual(intent.concept["route"], "aesthetic")

    def test_existing_meme_route_untouched(self):
        payload = self._payload()
        payload["concept"]["route"] = "meme"
        payload["concept"]["meme_source"] = "hotspot"
        intent = director.intent_from_json(payload, "做个梗图")
        self.assertEqual(intent.concept["meme_source"], "hotspot")


class LoreFallbackTest(unittest.TestCase):
    """§1.4：goal 被模型泛化时，用 raw 再检索一次梗卡。"""

    def test_goal_generalized_raw_hits(self):
        intent = director.Intent(
            action="create",
            scenario="create",
            goal="做一组3张16:9宣传图，修仙大战题材，男性角色帅气沉稳有掌控感，银发少女可爱俏皮，整体震撼大气",
            raw="帮我做一组3张16:9的凡人修仙传边界大战宣传图，韩立名震天南，银月二五仔可爱俏皮",
        )
        brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(brief.extra["lore"]["id"], "fanren_bianjie")

    def test_no_hit_keeps_lore_absent(self):
        intent = director.Intent(
            action="create",
            scenario="create",
            goal="画一张好看的风景图",
            raw="随便画点好看的，不用管梗",
        )
        brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertNotIn("lore", brief.extra)


class IdeatorLoreTest(unittest.TestCase):
    """§2.3：创意总监吃梗要素卡。"""

    def test_concept_system_has_lore_rule(self):
        self.assertIn("梗要素卡", ideator.CONCEPT_SYSTEM)

    def test_make_concept_sends_card(self):
        seen: dict = {}

        def fake(system, user, think=False):
            seen["system"] = system
            seen["user"] = user
            return json.dumps(
                {
                    "route": "meme",
                    "title": "平A先手",
                    "hook": "被诸葛青打到神志不清",
                    "visual": "游戏HUD火球风绳图标挂在画面上",
                    "meme_source": "subject",
                },
                ensure_ascii=False,
            )

        card = lore_card()
        concept = ideator.make_concept(
            "做一组梗图", scenario="meme", lore=card, chat_fn=fake, mock=False
        )
        self.assertEqual(concept["route"], "meme")
        self.assertIn(card["title"], seen["user"])
        self.assertIn("画面要有：", seen["user"])
        self.assertIn("HUD", seen["user"])
        self.assertIn("梗要素卡", seen["system"])

    def test_mock_returns_empty(self):
        self.assertEqual(
            ideator.make_concept("做一组梗图", scenario="meme", lore=lore_card(), mock=True),
            {},
        )


class BriefConceptRewriteTest(unittest.TestCase):
    """§2.4：梗图 + 命中梗卡 → 概念以梗卡为准重写；create 不重写。"""

    def test_meme_rewrites_concept(self):
        better = {
            "route": "meme",
            "title": "被艾特的都是扎啤",
            "hook": "灭霸在校园被小浣熊公开处刑",
            "visual": "灭霸哭着跑，小浣熊举手机",
            "meme_source": "subject",
            "swap_hint": "",
        }
        with patch("agent.ui.ideator.make_concept", return_value=better) as spy:
            intent = director.Intent(
                action="create", scenario="meme", goal="灭霸和小浣熊以及扎啤梗，做个梗图"
            )
            brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(spy.call_args.kwargs["lore"]["id"], "meme_mieba_zhapi")
        self.assertEqual(brief.extra["concept"]["title"], "被艾特的都是扎啤")

    def test_create_does_not_rewrite(self):
        with patch("agent.ui.ideator.make_concept") as spy:
            intent = director.Intent(
                action="create", scenario="create", goal="帮我画一张韩立名震天南的宣传图"
            )
            brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(spy.call_count, 0)
        self.assertEqual(brief.extra["lore"]["id"], "fanren_bianjie")


class PromptsmithPriorityTest(unittest.TestCase):
    """§3：must_include 排最前、全部列出、concept 不得顶掉。"""

    def _brief(self) -> Brief:
        return Brief(
            goal="灭霸校园梗",
            scenario="create",
            extra={
                "extra_text": "灭霸校园梗",
                "concept": {"title": "校园", "hook": "被围观", "visual": "灭霸在校园被同学围观"},
                "lore": {
                    "title": "MJ 宇宙",
                    "gist": "灭霸被欺负",
                    "points": ["反差：大反派变受气包"],
                    "must_include": ["元素A", "元素B", "元素C", "元素D", "元素E"],
                    "captions": ["我家灭霸不哭"],
                },
            },
        )

    def test_composition_order_and_full_list(self):
        compiled = promptsmith.compile_prompt(SimpleNamespace(mock=True), self._brief())
        composition = compiled.composition
        must_at = composition.index("画面必须出现（缺一不可）")
        concept_at = composition.index("创意画面")
        self.assertLess(must_at, concept_at)
        for item in ("元素A", "元素B", "元素C", "元素D", "元素E"):
            self.assertIn(item, composition)
        self.assertIn("不得替换或省略", composition)

    def test_user_prompt_order(self):
        text = promptsmith._user_prompt(self._brief(), "", "")
        self.assertLess(text.index("画面必须出现（缺一不可）"), text.index("创意概念"))


class LoreJsonTest(unittest.TestCase):
    """§3.3：lore.json 的 visual_symbols 换成可画形态。"""

    def test_zhugeqing_visual_symbols(self):
        entries = {item["id"]: item for item in researcher.load_lore()}
        self.assertEqual(
            set(entries), {"yiren_zhugeqing", "fanren_bianjie", "meme_mieba_zhapi"}
        )
        symbols = entries["yiren_zhugeqing"]["visual_symbols"]
        joined = "、".join(symbols)
        self.assertNotIn("技能名小字", joined)
        self.assertIn("HUD", joined)
        self.assertIn("技能图标", joined)


if __name__ == "__main__":
    unittest.main()
