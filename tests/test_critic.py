"""A1-2 评审器测试：临时目录造图、patch gateway.chat，零真实 API 调用。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from agent import critic
from agent.contracts import Brief
from agent.critic import (
    CriticError,
    CriticVerdict,
    build_review_messages,
    evaluate,
    hard_fail_labels,
    local_check,
    parse_verdict,
    retry_note,
    review_with_vlm,
    should_retry,
)
from modules import gateway


def make_brief(**kwargs) -> Brief:
    data = {
        "goal": "把这张图改成水彩，别改脸",
        "scenario": "style",
        "style": "水彩",
        "mode": "轻量",
        "hard_requirements": ["no_face_change"],
        "inputs": ["a.png"],
        "extra": {"raw": "把这张图改成水彩，别改脸"},
    }
    data.update(kwargs)
    return Brief(**data)


def verdict_json(scores: dict | None = None, hard_fails: list | None = None) -> str:
    payload = {
        "scores": scores or {key: 4 for key in critic.WEIGHTS},
        "hard_fails": hard_fails or [],
        "reasons": ["整体可用"],
        "suggestions": ["保持风格"],
    }
    return json.dumps(payload, ensure_ascii=False)


class BaseCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.valid = self.tmp / "valid.png"
        self.blank = self.tmp / "blank.png"
        self.tiny = self.tmp / "tiny.png"
        self._make_images()
        self.brief = make_brief()

    def _make_images(self):
        rng = np.random.default_rng(7)
        noise = rng.integers(0, 256, (256, 256, 3), dtype=np.uint8)
        Image.fromarray(noise, "RGB").save(self.valid)
        Image.new("RGB", (256, 256), (128, 128, 128)).save(self.blank)
        tiny_noise = rng.integers(0, 256, (64, 64, 3), dtype=np.uint8)
        Image.fromarray(tiny_noise, "RGB").save(self.tiny)

    def run_mock(self, goal: str = "critic"):
        return gateway.new_run(goal, mock=True, runs_root=self.tmp)

    def run_real(self, goal: str = "critic"):
        return gateway.new_run(goal, mock=False, runs_root=self.tmp)


class LocalCheckTest(BaseCase):
    def test_valid_image(self):
        result = local_check(self.valid)
        self.assertTrue(result["ok"])
        self.assertEqual(result["hard_fails"], [])
        self.assertEqual(result["width"], 256)
        self.assertEqual(result["height"], 256)

    def test_blank_image(self):
        result = local_check(self.blank)
        self.assertFalse(result["ok"])
        self.assertIn("blank", result["hard_fails"])

    def test_tiny_image(self):
        result = local_check(self.tiny)
        self.assertFalse(result["ok"])
        self.assertIn("too_small", result["hard_fails"])

    def test_missing_image(self):
        result = local_check(self.tmp / "no_such.png")
        self.assertFalse(result["ok"])
        self.assertIn("unreadable", result["hard_fails"])


class ParseVerdictTest(BaseCase):
    def test_all_four(self):
        verdict = parse_verdict(verdict_json())
        self.assertEqual(verdict.score, 4.0)
        self.assertTrue(verdict.passed)
        self.assertEqual(verdict.method, "vlm")

    def test_all_three_fails(self):
        verdict = parse_verdict(verdict_json(scores={key: 3 for key in critic.WEIGHTS}))
        self.assertFalse(verdict.passed)
        self.assertIn("低于", "、".join(verdict.reasons))

    def test_hard_fail_blocks_pass(self):
        verdict = parse_verdict(
            verdict_json(scores={key: 5 for key in critic.WEIGHTS}, hard_fails=["no_text"])
        )
        self.assertFalse(verdict.passed)
        self.assertEqual(verdict.hard_fails, ["no_text"])

    def test_unknown_hard_fail_kept(self):
        verdict = parse_verdict(verdict_json(hard_fails=["strange_fail"]))
        self.assertIn("strange_fail", verdict.hard_fails)
        self.assertFalse(verdict.passed)

    def test_fenced_json(self):
        text = "结果如下：\n```json\n" + verdict_json() + "\n```\n以上。"
        verdict = parse_verdict(text)
        self.assertEqual(verdict.score, 4.0)

    def test_missing_dimension(self):
        scores = {key: 4 for key in critic.WEIGHTS if key != "clean"}
        with self.assertRaises(CriticError) as ctx:
            parse_verdict(verdict_json(scores=scores))
        self.assertIn("clean", str(ctx.exception))

    def test_invalid_json(self):
        with self.assertRaises(CriticError):
            parse_verdict("这不是 JSON")


class EvaluateTest(BaseCase):
    def test_mock_passes_after_local(self):
        verdict = evaluate(self.run_mock(), self.valid, self.brief)
        self.assertEqual(verdict.method, "mock")
        self.assertTrue(verdict.passed)
        self.assertIsNone(verdict.score)
        self.assertIn("未做画面评审", "、".join(verdict.reasons))

    def test_local_failure_before_mock(self):
        verdict = evaluate(self.run_mock(), self.blank, self.brief)
        self.assertFalse(verdict.passed)
        self.assertEqual(verdict.method, "local")
        self.assertIn("blank", verdict.hard_fails)

    def test_injected_reviewer(self):
        def reviewer(image_path, brief):
            return CriticVerdict(
                passed=False,
                hard_fails=["no_text"],
                suggestions=["去掉文字再试"],
            )

        verdict = evaluate(self.run_mock(), self.valid, self.brief, reviewer=reviewer)
        self.assertFalse(verdict.passed)
        self.assertEqual(verdict.method, "injected")
        self.assertEqual(verdict.suggestions, ["去掉文字再试"])

    def test_injected_reviewer_wrong_type(self):
        with self.assertRaises(CriticError):
            evaluate(self.run_mock(), self.valid, self.brief, reviewer=lambda p, b: {"passed": True})

    def test_local_only(self):
        verdict = evaluate(self.run_mock(), self.valid, self.brief, local_only=True)
        self.assertTrue(verdict.passed)
        self.assertEqual(verdict.method, "local")


class RetryTest(BaseCase):
    def test_should_retry(self):
        failed = CriticVerdict(passed=False, hard_fails=["no_text"])
        self.assertTrue(should_retry(failed, images_left=1))
        self.assertFalse(should_retry(failed, images_left=0))
        refused = CriticVerdict(passed=False, hard_fails=["content_refused"])
        self.assertFalse(should_retry(refused, images_left=3))
        self.assertFalse(should_retry(CriticVerdict(passed=True), images_left=3))

    def test_retry_note(self):
        verdict = CriticVerdict(passed=False, suggestions=["换个提示词", "换个提示词"])
        self.assertIn("换个提示词", retry_note(verdict))
        self.assertEqual(retry_note(CriticVerdict(passed=False)), "按硬要求再试一次")

    def test_hard_fail_labels(self):
        verdict = CriticVerdict(passed=False, hard_fails=["no_text", "strange_fail"])
        self.assertEqual(hard_fail_labels(verdict), ["不加字", "strange_fail"])


class MessagesTest(BaseCase):
    def test_build_review_messages(self):
        system, user, extra = build_review_messages(self.brief, self.valid)
        self.assertIn("只输出 JSON", system)
        self.assertIn("不改脸", user)
        self.assertIn("no_face_change", user)
        self.assertEqual(len(extra), 1)
        self.assertTrue(extra[0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))

    # 98 号：硬要求「无」时 VLM 仍判了 no_face_change → prompt 明确「只能填硬要求里的项」
    # 99 号：取消轻量/彻底 → 评审只按单一「标准渲染」口径说话
    def test_build_review_messages_hard_fail_rule(self):
        system, user, extra = build_review_messages(self.brief, self.valid)
        self.assertIn("硬失败规则：hard_fails 里只能填「硬要求」中列出的项", user)
        self.assertIn("硬要求为「无」时 hard_fails 必须是空数组", user)
        self.assertIn("渲染口径：标准渲染", user)
        self.assertIn("不得因为背景、氛围或配饰变了就判硬失败", user)
        self.assertNotIn("强度：", user)
        self.assertNotIn("强度说明：", user)

        bare = make_brief(hard_requirements=[])
        _, bare_user, _ = build_review_messages(bare, self.valid)
        self.assertIn("硬要求：无", bare_user)
        self.assertNotIn("轻量", bare_user)
        self.assertNotIn("彻底", bare_user)

    def test_build_review_messages_includes_concept(self):
        brief = make_brief(hard_requirements=[])
        brief.extra = dict(brief.extra or {})
        brief.extra["concept"] = {"title": "机械打工犬", "hook": "被裁的柴犬等一单外卖", "visual": "霓虹雨夜便利店"}
        _, user, _ = build_review_messages(brief, self.valid)
        self.assertIn("创意概念：《机械打工犬》", user)
        self.assertIn("霓虹雨夜便利店", user)

    def test_review_with_vlm_success(self):
        with patch.object(critic.gateway, "chat", return_value=verdict_json()):
            verdict = review_with_vlm(self.run_real(), self.valid, self.brief)
        self.assertEqual(verdict.method, "vlm")
        self.assertTrue(verdict.passed)

    def test_review_with_vlm_mock_text(self):
        with patch.object(critic.gateway, "chat", return_value="【MOCK】假装评审"):
            with self.assertRaises(CriticError):
                review_with_vlm(self.run_real(), self.valid, self.brief)

    def test_review_with_vlm_empty(self):
        with patch.object(critic.gateway, "chat", return_value=None):
            with self.assertRaises(CriticError):
                review_with_vlm(self.run_real(), self.valid, self.brief)


class VerdictDictTest(unittest.TestCase):
    def test_round_trip(self):
        verdict = CriticVerdict(
            passed=False,
            score=3.2,
            hard_fails=["no_text"],
            reasons=["有文字"],
            suggestions=["去掉文字"],
            details={"scores": {"subject": 4}},
            method="vlm",
        )
        self.assertEqual(CriticVerdict.from_dict(verdict.to_dict()).to_dict(), verdict.to_dict())

    def test_empty_dict(self):
        verdict = CriticVerdict.from_dict({})
        self.assertFalse(verdict.passed)
        self.assertIsNone(verdict.score)
        self.assertEqual(verdict.hard_fails, [])
        self.assertEqual(verdict.method, "local")


    def test_review_prompt_follows_route(self):
        # 101 号：评审 prompt 按创作路线补口径；老概念（无 route）不加
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "review.jpg"
            Image.new("RGB", (32, 32), (90, 140, 190)).save(image, format="JPEG")

            meme = make_brief(
                extra={
                    "raw": "做张梗图",
                    "concept": {
                        "route": "meme",
                        "title": "早八冲刺",
                        "hook": "咖啡飞了",
                        "visual": "站台狂奔",
                    },
                }
            )
            _, user, _ = build_review_messages(meme, image)
            self.assertIn("反差梗", user)
            self.assertIn("梗有没有落地", user)

            aesthetic = make_brief(
                extra={
                    "raw": "做张好看的",
                    "concept": {
                        "route": "aesthetic",
                        "title": "晨光",
                        "hook": "站台的光",
                        "visual": "逆光",
                    },
                }
            )
            _, user, _ = build_review_messages(aesthetic, image)
            self.assertIn("美感大片", user)
            self.assertIn("质感、光影、构图", user)

            old = make_brief(
                extra={
                    "raw": "做张好看的",
                    "concept": {"title": "晨光", "hook": "站台的光", "visual": "逆光"},
                }
            )
            _, user, _ = build_review_messages(old, image)
            self.assertNotIn("反差梗", user)
            self.assertNotIn("美感大片", user)


if __name__ == "__main__":
    unittest.main()
