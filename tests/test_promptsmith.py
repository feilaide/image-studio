"""A3-5 Prompt 编译器测试：全部离线，LLM 用 chat_fn 注入。"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from agent import promptsmith
from agent.contracts import Brief

SECTIONS = ("【主体】", "【画风】", "【构图】", "【光线】", "【禁止】")


def make_brief(**kwargs) -> Brief:
    data = {
        "goal": "把这张图改成水彩，别改脸",
        "scenario": "style",
        "style": "水彩",
        "mode": "轻量",
        "hard_requirements": [],
        "inputs": ["portrait.png"],
        "max_images": 1,
    }
    data.update(kwargs)
    return Brief(**data)


class RuleCompileTest(unittest.TestCase):
    def test_rule_compile_has_five_sections(self):
        compiled = promptsmith.rule_compile(make_brief(), style_prompt="水彩笔触")
        text = compiled.to_prompt()
        for tag in SECTIONS:
            self.assertIn(tag, text)
        self.assertEqual(compiled.source, "rule")

    def test_rule_compile_hard_requirements(self):
        brief = make_brief(hard_requirements=["no_face_change", "no_text"])
        text = promptsmith.rule_compile(brief).to_prompt()
        self.assertIn("不要改变五官", text)
        self.assertIn("不要出现文字", text)

    def test_rule_compile_gongbi_guard(self):
        brief = make_brief(style="国风工笔", inputs=["portrait.png"])
        text = promptsmith.rule_compile(brief, style_prompt="工笔线描").to_prompt()
        self.assertIn("人脸保持写实", text)

    def test_rule_compile_keeps_long_extra(self):
        extra = "细节" * 150  # 300 字，旧上限 120 会被截断
        compiled = promptsmith.rule_compile(make_brief(), extra=extra)
        self.assertIn(extra, compiled.to_prompt())


class CompilePromptTest(unittest.TestCase):
    def test_compile_falls_back_on_mock(self):
        run = SimpleNamespace(mock=True)
        compiled = promptsmith.compile_prompt(run, make_brief())
        self.assertEqual(compiled.source, "rule")

    def test_compile_uses_llm_json(self):
        payload = (
            '{"subject":"一只柯基","style_detail":"水彩","composition":"居中",'
            '"lighting":"柔光","negative":"不要文字"}'
        )
        run = SimpleNamespace(mock=False)
        compiled = promptsmith.compile_prompt(run, make_brief(), chat_fn=lambda s, u: payload)

        self.assertEqual(compiled.source, "llm")
        self.assertEqual(compiled.subject, "一只柯基")
        self.assertIn("【主体】一只柯基", compiled.to_prompt())

    def test_compile_falls_back_on_bad_json(self):
        run = SimpleNamespace(mock=False)
        compiled = promptsmith.compile_prompt(run, make_brief(), chat_fn=lambda s, u: "随便一段话")
        self.assertEqual(compiled.source, "rule")


if __name__ == "__main__":
    unittest.main()
