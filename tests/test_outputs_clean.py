"""104 号：演练 / 测试产物隔离回归。

锁三件事：
1. mock（演练）运行的成品落 `outputs/_mock/`，真实模式仍落 `outputs/` 顶层；
2. 作品库 `app._collect_works` 只扫顶层文件，`_mock/` 子目录天然不可见；
3. 测试脚本不再把验证图写进仓库 `outputs/`。

零联网：`_handle_deliver` 只搬运本地图，`prepare` 建运行目录不发请求。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import gradio as gr

gr.Blocks.launch = lambda *a, **k: None  # 只取函数，不真起服务

import app
from agent.contracts import Brief
from agent.runtime import AgentRuntime
from PIL import Image


class DeliverCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.outputs = self.tmp / "outputs"
        self.outputs.mkdir()
        self.image = self.tmp / "src.png"
        Image.new("RGB", (64, 64), (200, 30, 30)).save(self.image)
        self.brief = Brief(
            goal="把这张图改成水彩，别改脸",
            scenario="style",
            style="水彩",
            inputs=[str(self.image)],
            max_images=1,
            budget_cny=1.0,
            max_seconds=60,
        )

    def deliver(self, mock: bool) -> dict:
        runtime = AgentRuntime(runs_root=self.tmp / "runs", outputs_dir=self.outputs, mock=mock)
        runtime.prepare(self.brief)
        result = runtime._handle_deliver(runtime.run_ctx, None, {"image": str(self.image)})
        self.assertTrue(result.ok, result.note)
        return result.data


class TestMockDeliver(DeliverCase):
    def test_mock_goes_to_mock_subdir(self):
        data = self.deliver(mock=True)
        final = Path(data["final"])
        self.assertTrue(final.is_file())
        self.assertEqual(final.parent.name, "_mock")
        self.assertEqual(final.parent.parent, self.outputs)
        # 顶层不能再出现 agent_*.jpg（作品库扫的就是顶层）
        self.assertEqual(list(self.outputs.glob("agent_*.jpg")), [])

    def test_real_mode_stays_top_level(self):
        data = self.deliver(mock=False)
        final = Path(data["final"])
        self.assertTrue(final.is_file())
        self.assertEqual(final.parent, self.outputs)

    def test_mock_deliver_invisible_to_works_library(self):
        self.deliver(mock=True)
        Image.new("RGB", (8, 8), (10, 200, 10)).save(self.outputs / "real.jpg")

        items, total = app._collect_works(self.outputs)
        self.assertEqual(total, 1)
        self.assertEqual([p.name for p in items], ["real.jpg"])


class TestCaptionScript(unittest.TestCase):
    def test_script_uses_temp_dir(self):
        src = (ROOT / "tests" / "test_caption_local.py").read_text(encoding="utf-8")
        self.assertIn("mkdtemp", src)
        self.assertNotIn('PROJECT_ROOT / "outputs"', src)

    def test_no_leftover_caption_images(self):
        self.assertEqual(list((ROOT / "outputs").glob("_meme_test_*")), [])


class TestOutputsDirUntouched(unittest.TestCase):
    def test_no_test_writes_repo_outputs(self):
        # test_real_samples.py 是手动脚本（需真实 API）；本文件里该字符串只出现在断言中
        skip = {"test_real_samples.py", "test_outputs_clean.py"}
        offenders = []
        for path in sorted((ROOT / "tests").glob("test_*.py")):
            if path.name in skip:
                continue
            if 'PROJECT_ROOT / "outputs"' in path.read_text(encoding="utf-8"):
                offenders.append(path.name)
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
