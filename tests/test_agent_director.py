"""A4-2 对话导演测试：规则兜底 + LLM JSON 路径，全部离线。"""

from __future__ import annotations

import json
import unittest

from agent import director


class RuleTest(unittest.TestCase):
    """§4.2 规则兜底（mock=True 时不出网）。"""

    def test_rule_style_scene(self):
        # 106 号：有图 + 明确「改成」→ 仍走风格化（自由创作只管从零画）
        intent = director.parse_intent("把这张图改成国风工笔", has_input=True, mock=True)
        self.assertEqual(intent.scenario, "style")
        self.assertEqual(intent.style, "国风工笔")
        self.assertEqual(intent.action, "create")

    def test_rule_missing_image(self):
        intent = director.parse_intent("改成国风工笔", has_input=False, mock=True)
        self.assertIn("参考图", intent.missing)
        self.assertEqual(intent.action, "create")

    def test_rule_ask(self):
        intent = director.parse_intent("彻底和轻量有什么区别", mock=True)
        self.assertEqual(intent.action, "ask")
        self.assertEqual(intent.scenario, "")
        self.assertEqual(intent.missing, ())

    def test_rule_hards(self):
        intent = director.parse_intent("不改脸、不加字，做张水彩", mock=True)
        self.assertEqual(len(intent.hards), 2)
        self.assertIn("no_face_change", intent.hards)
        self.assertIn("no_text", intent.hards)
        self.assertEqual(intent.style, "水彩")


class LLMTest(unittest.TestCase):
    """§4.1 LLM 路径：合法 JSON 生效，乱码退回规则。"""

    def test_llm_json_path(self):
        payload = json.dumps(
            {
                "action": "create",
                "scenario": "compose",
                "style": "水彩",
                "mode": "彻底",
                "hards": ["no_text", "别改脸"],
                "goal": "把主角和猫合成到雨夜街头",
                "say": "按水彩合成，先看计划。",
                "concept": {
                    "title": "雨夜搭子",
                    "hook": "社恐主角雨夜被一只猫强行收留",
                    "visual": "霓虹反光的水洼里一人一猫并排蹲着",
                },
            },
            ensure_ascii=False,
        )
        intent = director.parse_intent(
            "把主角和猫合成一下",
            has_input=True,
            chat_fn=lambda system, user, think=False: payload,
        )
        self.assertEqual(intent.action, "create")
        self.assertEqual(intent.scenario, "compose")
        self.assertEqual(intent.style, "水彩")
        # 99 号：LLM 就算回 mode=彻底 也一律归一到标准档
        self.assertEqual(intent.mode, "标准")
        self.assertEqual(intent.hards, ("no_text",))  # 自然语言那条被丢弃
        self.assertEqual(intent.goal, "把主角和猫合成到雨夜街头")
        self.assertEqual(intent.say, "按水彩合成，先看计划。")
        self.assertEqual(intent.concept["title"], "雨夜搭子")
        self.assertIn("霓虹", intent.concept["visual"])

    # 98 号：真实对话里 LLM 没被要求也把 mode 判成「彻底」→ prompt 写死默认「轻量」、hards 没提就空
    # 99 号：档位取消 → prompt 改成「create 必须给 concept、ask 给空对象」+ hards 默认空
    def test_intent_prompt_sets_mode_and_hards_defaults(self):
        prompt = director.INTENT_SYSTEM
        self.assertNotIn('"mode"', prompt)
        self.assertIn("action=create 时必须给 concept", prompt)
        self.assertIn("hards 只在用户明确提到时才填", prompt)
        # 118 号：concept schema 扩成 5 个 key（以 route 开头，含 meme_source）
        self.assertIn('"concept":{"route"', prompt)
        self.assertIn("meme_source", prompt)

    def test_llm_concept_only_on_create(self):
        payload = json.dumps(
            {
                "action": "ask",
                "scenario": "",
                "say": "水彩最稳。",
                "concept": {"title": "不该保留", "hook": "x"},
            },
            ensure_ascii=False,
        )
        intent = director.parse_intent(
            "水彩怎么样",
            has_input=False,
            chat_fn=lambda system, user, think=False: payload,
        )
        self.assertEqual(intent.action, "ask")
        self.assertEqual(intent.concept, {})

    def test_rule_create_has_no_concept(self):
        intent = director.parse_intent("做一张水彩头像", has_input=True, mock=True)
        self.assertEqual(intent.action, "create")
        self.assertEqual(intent.concept, {})

    def test_llm_bad_json_falls_back(self):
        intent = director.parse_intent(
            "做一张水彩",
            has_input=False,
            chat_fn=lambda system, user, think=False: "随便说说",
        )
        self.assertIn(intent.action, ("ask", "create"))
        self.assertEqual(intent.style, "水彩")
        # 106 号：「做一张水彩」没有参考图也走自由创作，不再拦「缺参考图」
        self.assertEqual(intent.scenario, "create")
        self.assertEqual(intent.missing, ())

    # A5-2：带风格名的纯问句 → ask，不再回「先给我一张图」
    def test_rule_style_question_is_ask(self):
        for text in (
            "国风工笔能做人像吗",
            "水彩和赛博朋克哪个好",
            "水彩怎么用",
            "彻底和轻量差在哪",
        ):
            intent = director.intent_from_rules(text)
            self.assertEqual(intent.action, "ask", text)
            self.assertEqual(intent.missing, (), text)

    def test_rule_create_verbs_keep_create(self):
        cases = {
            "能不能做一张水彩头像": "水彩",
            "把这张图调成电影感": "电影感",
            "做一张水彩头像": "水彩",
            "来张梗图": "",
        }
        for text, style in cases.items():
            intent = director.intent_from_rules(text)
            self.assertEqual(intent.action, "create", text)
            self.assertEqual(intent.style, style, text)


if __name__ == "__main__":
    unittest.main()
