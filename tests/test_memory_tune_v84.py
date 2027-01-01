"""133 收口：记忆墙还原 → 同步 chat_state + 左栏「细节调试」清单。

零网络：只造 record dict，直接调纯函数。
"""
import tempfile
import unittest
from pathlib import Path

import PIL.Image as Image

from agent import ui


def _record(tmp: str) -> dict:
    path = Path(tmp) / "m.jpg"
    Image.new("RGB", (8, 8), (200, 120, 90)).save(path, "JPEG")
    return ui._memory_record(
        {
            "scenario": "style",
            "style": "赛博朋克",
            "mode": "标准",
            "hards": ["不改脸"],
            "goal": "把这张照片改成赛博朋克风",
            "concept": {"title": "霓虹打工犬"},
        },
        str(path),
        [{"role": "user", "content": "把这张照片改成赛博朋克风"}],
    )


class TestRestoreToTune(unittest.TestCase):

    def test_returns_ten_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = ui._restore_from_record(_record(tmp))
        self.assertEqual(len(out), 10)

    def test_state_feeds_tune_box(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = _record(tmp)
            out = ui._restore_from_record(record)
        state, box = out[8], out[9]
        self.assertIsInstance(state, dict)
        self.assertIn("intent", state)
        self.assertEqual(state["intent"]["style"], "赛博朋克")
        self.assertEqual(state["style"], "赛博朋克")
        self.assertEqual(state["hards"], ["不改脸"])
        self.assertEqual(state["image"], record["image"])
        self.assertIn("赛博朋克", box)
        self.assertIn("霓虹打工犬", box)
        self.assertNotIn(ui.TUNE_EMPTY, box)

    def test_empty_record_degrades_gracefully(self):
        # 空记录不崩：state 里没有风格/图，细节清单至少还有「场景」一行
        out = ui._restore_from_record({})
        self.assertEqual(len(out), 10)
        self.assertEqual(out[8]["style"], "")
        self.assertEqual(out[8]["image"], "")
        self.assertIn("ag-tune", out[9])

    def test_broken_lost_image_not_in_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = ui._memory_record(
                {"scenario": "style", "style": "水彩", "goal": "做张头像"},
                str(Path(tmp) / "gone.jpg"),
                [],
            )
            out = ui._restore_from_record(record)
        self.assertEqual(out[8]["image"], "")
        self.assertIn("水彩", out[9])

    def test_none_record_does_not_raise(self):
        out = ui._restore_from_record(None)
        self.assertEqual(len(out), 10)


class TestPickMemoryOutOfRange(unittest.TestCase):

    def test_out_of_range_returns_ten_updates(self):
        class Evt:
            index = 3

        out = ui._on_pick_memory(Evt(), [])
        self.assertEqual(len(out), 10)
        self.assertTrue(all(item.get("visible") is None for item in out[1:4]))

    def test_valid_index_restores(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = _record(tmp)

            class Evt:
                index = 0

            out = ui._on_pick_memory(Evt(), [record])
        self.assertEqual(len(out), 10)
        self.assertIn("赛博朋克", out[9])


class TestSelectWiring(unittest.TestCase):
    """memory_list.select 的 outputs 必须带上 chat_state 和 tune_box。"""

    def test_outputs_include_state_and_tune(self):
        src = (Path(__file__).resolve().parent.parent / "agent" / "ui.py").read_text(encoding="utf-8")
        i = src.index("memory_list.select(")
        seg = src[i:i + 600]
        self.assertIn("goal_box,", seg)
        self.assertIn("chat_state,", seg)
        self.assertIn("tune_box,", seg)

    def test_new_chat_refills_wall_not_clears(self):
        # v84 验收修：点「＋ 新对话」后图墙按记忆库回填，不能清成 []
        with tempfile.TemporaryDirectory() as tmp:
            record = _record(tmp)
            out = ui._memory_refill([record])
        self.assertEqual([item[0] for item in out["value"]], [record["image"]])
        self.assertEqual(ui._memory_refill([])["value"], [])
        src = (Path(__file__).resolve().parent.parent / "agent" / "ui.py").read_text(encoding="utf-8")
        i = src.index("new_chat_btn.click(")
        seg = src[i:i + 700]
        self.assertIn("_memory_refill", seg)
        self.assertNotIn("value=[]", seg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
