"""121 号：梗图语气分轨（roast 吐槽讽刺 / cute 可爱反差 / none）。零联网。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from agent import critic, director, ideator, promptsmith, researcher, ui
from agent.contracts import Brief


class DetectToneTest(unittest.TestCase):
    def test_roast(self):
        self.assertEqual(ideator.detect_tone("被诸葛青打到神志不清，烦死了"), "roast")

    def test_cute(self):
        self.assertEqual(ideator.detect_tone("银月可爱俏皮一点，别太严肃"), "cute")

    def test_none(self):
        self.assertEqual(ideator.detect_tone("做一张赛博朋克壁纸"), "none")

    def test_roast_wins(self):
        self.assertEqual(ideator.detect_tone("这角色太离谱了，但也可以可爱点"), "roast")


class NormalizeToneTest(unittest.TestCase):
    def test_roast_upper(self):
        concept = ideator.normalize_concept(
            {"route": "meme", "title": "x", "hook": "y", "visual": "z", "tone": "ROAST"}
        )
        self.assertEqual(concept["tone"], "roast")
        self.assertEqual(concept["route"], "meme")
        self.assertEqual(concept["meme_source"], "subject")

    def test_invalid_tone(self):
        concept = ideator.normalize_concept(
            {"route": "meme", "title": "x", "hook": "y", "visual": "z", "tone": "huge"}
        )
        self.assertEqual(concept["tone"], "none")

    def test_old_dict_without_tone(self):
        concept = ideator.normalize_concept(
            {"route": "aesthetic", "title": "雨夜", "hook": "等单", "visual": "门口"}
        )
        self.assertEqual(concept["tone"], "none")
        self.assertEqual(concept["title"], "雨夜")


class IntentToneTest(unittest.TestCase):
    def test_intent_system_mentions_tone(self):
        self.assertIn('"tone"', director.INTENT_SYSTEM)
        self.assertIn("roast", director.INTENT_SYSTEM)
        self.assertIn("cute", director.INTENT_SYSTEM)


class BriefToneTest(unittest.TestCase):
    def test_roast_brief(self):
        intent = director.Intent(
            action="create", scenario="meme", goal="被诸葛青打到神志不清，做一张梗图"
        )
        brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(brief.extra["tone"], "roast")

    def test_cute_brief(self):
        intent = director.Intent(
            action="create", scenario="create", goal="银月可爱俏皮一点，别太严肃的组图"
        )
        brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(brief.extra["tone"], "cute")

    def test_none_brief(self):
        intent = director.Intent(action="create", scenario="create", goal="做一组灭霸梗图")
        brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(brief.extra["tone"], "none")

    def test_concept_tone_wins(self):
        intent = director.Intent(
            action="create",
            scenario="create",
            goal="做一张海报",
            concept={"route": "aesthetic", "title": "雨夜", "hook": "等单", "tone": "roast"},
        )
        brief = ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(brief.extra["tone"], "roast")

    def test_rewrite_passes_tone(self):
        with patch("agent.ui.ideator.make_concept", return_value={}) as spy:
            intent = director.Intent(
                action="create", scenario="meme", goal="被诸葛青打到神志不清，做一张梗图"
            )
            ui._brief_from_intent(intent, "", mock=True)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(spy.call_args.kwargs["tone"], "roast")


class PromptsmithToneTest(unittest.TestCase):
    def _brief(self, tone: str) -> Brief:
        extra = {"extra_text": "x", "concept": {"title": "t", "hook": "h", "visual": "主体被围观"}}
        if tone:
            extra["tone"] = tone
        return Brief(goal="做张梗图", scenario="create", extra=extra)

    def test_roast(self):
        compiled = promptsmith.rule_compile(self._brief("roast"))
        self.assertIn("吐槽讽刺向", compiled.composition)
        self.assertIn("禁止画成帅气海报", compiled.composition)
        self.assertNotIn("可爱反差萌", compiled.composition)
        self.assertIn("吐槽讽刺向", promptsmith._user_prompt(self._brief("roast"), "", ""))

    def test_cute(self):
        compiled = promptsmith.rule_compile(self._brief("cute"))
        self.assertIn("可爱反差萌", compiled.composition)
        self.assertIn("禁止坏笑/阴笑/偷瞄", compiled.composition)
        self.assertNotIn("吐槽讽刺向", compiled.composition)

    def test_none(self):
        for tone in ("none", ""):
            compiled = promptsmith.rule_compile(self._brief(tone))
            self.assertNotIn("吐槽讽刺向", compiled.composition)
            self.assertNotIn("可爱反差萌", compiled.composition)


class CriticToneTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path

        import numpy as np
        from PIL import Image

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        rng = np.random.default_rng(5)
        data = rng.integers(0, 256, (128, 128, 3), dtype=np.uint8)
        self.image = Path(self._tmp.name) / "img.png"
        Image.fromarray(data, "RGB").save(self.image)

    def user(self, tone: str) -> str:
        extra = {"tone": tone} if tone else {}
        _, user, _ = critic.build_review_messages(
            Brief(goal="梗图", scenario="meme", extra=extra), self.image
        )
        return user

    def test_roast(self):
        user = self.user("roast")
        self.assertIn("吐槽讽刺向口径", user)
        self.assertIn("没有讽刺到位", user)
        self.assertNotIn("可爱向口径", user)

    def test_cute(self):
        user = self.user("cute")
        self.assertIn("可爱向口径", user)
        self.assertIn("表情跑偏", user)
        self.assertIn("有猥琐感", user)
        self.assertNotIn("吐槽讽刺向口径", user)

    def test_none(self):
        for tone in ("none", ""):
            user = self.user(tone)
            self.assertNotIn("吐槽讽刺向口径", user)
            self.assertNotIn("可爱向口径", user)


class LoreToneCopyTest(unittest.TestCase):
    def test_cards(self):
        entries = {item["id"]: item for item in researcher.load_lore()}
        fanren = entries["fanren_bianjie"]
        points = "；".join(fanren["points"])
        self.assertNotIn("偷瞄", points)
        self.assertNotIn("背刺", points)
        self.assertIn("禁止坏笑", points)

        zhuge = entries["yiren_zhugeqing"]
        self.assertEqual(zhuge["captions"][0], "平A先手，你拿什么跟我打")
        self.assertIn("超模", "；".join(zhuge["captions"]))
        self.assertIn("专门跪着", "；".join(zhuge["points"]))
        self.assertIn("HUD", "；".join(zhuge["visual_symbols"]))
        self.assertEqual(
            set(entries), {"yiren_zhugeqing", "fanren_bianjie", "meme_mieba_zhapi"}
        )


if __name__ == "__main__":
    unittest.main()
