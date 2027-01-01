"""103 号：头像裁切 / 双槽轮换 / 路径兜底 + app.py 接线断言（全部离线）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image

from modules import avatar as avatar_mod

APP_SOURCE = (
    Path(__file__).resolve().parent.parent / "app.py"
).read_text(encoding="utf-8")


class SaveAvatarTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.source = self.base / "red.png"
        Image.new("RGB", (600, 400), (200, 40, 40)).save(self.source, format="PNG")

    def test_crop_and_slot_rotation(self):
        first = avatar_mod.save_avatar_image(self.source, base_dir=self.base)
        self.assertEqual(first, "assets/avatar/user_avatar_a.jpg")
        saved = self.base / "assets" / "avatar" / "user_avatar_a.jpg"
        self.assertTrue(saved.is_file())
        with Image.open(saved) as image:
            self.assertEqual(image.size, (256, 256))
            self.assertEqual(image.format, "JPEG")

        second = avatar_mod.save_avatar_image(self.source, base_dir=self.base)
        self.assertEqual(second, "assets/avatar/user_avatar_b.jpg")
        self.assertTrue((self.base / "assets" / "avatar" / "user_avatar_b.jpg").is_file())

        third = avatar_mod.save_avatar_image(self.source, base_dir=self.base)
        self.assertEqual(third, "assets/avatar/user_avatar_a.jpg")

    def test_rejects_too_large_and_bad_files(self):
        self.assertEqual(
            avatar_mod.save_avatar_image(self.source, base_dir=self.base, max_bytes=10), ""
        )
        text = self.base / "note.txt"
        text.write_text("hello", encoding="utf-8")
        self.assertEqual(avatar_mod.save_avatar_image(text, base_dir=self.base), "")
        self.assertEqual(
            avatar_mod.save_avatar_image(self.base / "nope.png", base_dir=self.base), ""
        )


class ResolveAvatarTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def test_default_and_existing(self):
        self.assertEqual(
            avatar_mod.resolve_avatar_path(None, base_dir=self.base),
            avatar_mod.DEFAULT_AVATAR_REL,
        )
        self.assertEqual(
            avatar_mod.resolve_avatar_path(
                "assets/avatar/user_avatar_a.jpg", base_dir=self.base
            ),
            avatar_mod.DEFAULT_AVATAR_REL,
        )

        folder = self.base / "assets" / "avatar"
        folder.mkdir(parents=True)
        Image.new("RGB", (64, 64), (10, 20, 30)).save(
            folder / "user_avatar_a.jpg", format="JPEG"
        )
        self.assertEqual(
            avatar_mod.resolve_avatar_path(
                "assets/avatar/user_avatar_a.jpg", base_dir=self.base
            ),
            "assets/avatar/user_avatar_a.jpg",
        )
        self.assertEqual(
            avatar_mod.resolve_avatar_path("", base_dir=self.base),
            avatar_mod.DEFAULT_AVATAR_REL,
        )


class AvatarWiringTest(unittest.TestCase):
    def test_app_has_avatar_dialog_and_persistence(self):
        for token in (
            'elem_id="avatar_hit"',
            'elem_id="avatar_dialog"',
            'storage_key="image_studio_avatar_v1"',
            "avatar_btn_upload",
            "avatar_btn_work",
            "avatar_btn_reset",
            "resolve_avatar_path",
            "save_avatar_image",
        ):
            self.assertIn(token, APP_SOURCE, token)

    def test_gallery_select_stores_picked_work(self):
        # 103-fix：作品库选图必须用 gallery.select 记下的选中项，不能把整份列表丢给按钮（那样只会取第一张）
        for token in (
            "avatar_gallery.select(",
            "avatar_pick = gr.State",
            "inputs=[avatar_pick]",
            "_avatar_select",
        ):
            self.assertIn(token, APP_SOURCE, token)
        self.assertNotIn("inputs=[avatar_gallery]", APP_SOURCE)

        from types import SimpleNamespace

        import app as studio

        picked, msg = studio._avatar_select(SimpleNamespace(value=("D:/x/作品A.jpg", None)))
        self.assertEqual(picked, "D:/x/作品A.jpg")
        self.assertIn("作品A.jpg", msg)
        # 实测 Gradio 6.32：gallery.select 的 evt.value = {"image": FileData, "caption": None}
        evt6 = SimpleNamespace(
            value={"image": {"path": "D:/x/作品B.jpg", "meta": {"_type": "gradio.FileData"}}, "caption": None}
        )
        picked6, msg6 = studio._avatar_select(evt6)
        self.assertEqual(picked6, "D:/x/作品B.jpg")
        self.assertNotIn("FileData", msg6)
        # 整份列表（老 bug 来源）不能当选中项：列表第一张只在上传/Gallery 直传场景用，select 收到 dict 才对
        self.assertEqual(studio._avatar_select(SimpleNamespace(value=None)), ("", ""))

    def test_app_keeps_default_logo_and_agent_load(self):
        self.assertEqual(
            avatar_mod.DEFAULT_AVATAR_REL, "assets/logo_danta_wing_art.png"
        )
        self.assertTrue(
            (Path(__file__).resolve().parent.parent / avatar_mod.DEFAULT_AVATAR_REL).is_file()
        )
        self.assertIn("DEFAULT_AVATAR_REL", APP_SOURCE)
        # v82：首次进站弹层已删（创作助手就是首页），头像恢复不动
        self.assertNotIn("app.load(_first_visit", APP_SOURCE)
        self.assertIn("app.load(_avatar_restore", APP_SOURCE)


if __name__ == "__main__":
    unittest.main()
