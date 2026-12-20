"""A3-2b 内容合规测试：全部离线，不调外部审核服务。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from agent.moderation import (
    ModerationError,
    check_text,
    load_terms,
    log_block,
    normalize,
)


class NormalizeTest(unittest.TestCase):
    def test_normalize_fullwidth(self):
        # 全角 Ａ/Ｂ、空格、零宽字符 → 归一化成 "ab"
        self.assertEqual(normalize("Ａ Ｂ\u200b"), "ab")


class TermsTest(unittest.TestCase):
    def test_load_terms_default(self):
        self.assertGreaterEqual(len(load_terms()), 10)


class CheckTextTest(unittest.TestCase):
    def test_check_text_blocks(self):
        with self.assertRaises(ModerationError):
            check_text("帮我画一个血腥的场面")

    def test_check_text_passes(self):
        # 不抛即通过
        check_text("一只柯基在草地上奔跑，水彩风")

    def test_check_text_ignores_spacing(self):
        with self.assertRaises(ModerationError):
            check_text("血 腥")


class LogTest(unittest.TestCase):
    def test_log_block_no_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "moderation.jsonl"
            log_block("brief", 7, path=path)
            lines = path.read_text(encoding="utf-8").splitlines()

        self.assertEqual(len(lines), 1)
        record = json.loads(lines[0])
        self.assertEqual(set(record), {"ts", "kind", "len"})
        # 日志只有计数信息，不含原文
        self.assertNotIn("血腥", lines[0])


if __name__ == "__main__":
    unittest.main()
