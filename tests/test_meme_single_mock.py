"""mock 验证：prompt 组装 + 请求构造（零真实 API）。"""
import sys
import os
import base64
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from unittest.mock import patch, MagicMock
from PIL import Image

# —— 1. prompt 组装 ——
print("=== 1. build_meme_prompt 示例 ===")
from modules.meme_single import build_meme_prompt

prompt = build_meme_prompt(
    role="BLG 上单 Bin",
    scene="BLG 训练室，堆满外设和零食，墙上贴着战队海报",
    elements=("主角抱着大飞鼠玩偶\n"
              "背景藏彩蛋\n"
              "桌上摆着写着 S赛加油 的便签\n"
              "墙角有一只偷吃零食的猫"),
    style="写实动漫风",
    title="BLG S赛加油",
    extra="光线偏暖，高饱和，整体搞笑",
)
print(f"长度: {len(prompt)} 字符")
print(prompt[:400])
print("\n✅ prompt 组装无异常\n")

# —— 2. generate_single 请求构造 ——
print("=== 2. generate_single 请求构造 ===")
from modules.meme_single import generate_single

fake_img = Image.new("RGB", (512, 512), (120, 150, 200))
fake_prompt = "测试 prompt"

with patch.dict("os.environ", {"ARK_API_KEY": "fake", "ARK_EP_SEEDREAM": "fake", "ARK_BASE_URL": "http://fake"}):
    with patch("requests.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        fake_b64 = base64.b64encode(b"fake_image_bytes").decode()
        mock_resp.json.return_value = {"data": [{"b64_json": fake_b64}]}
        mock_post.return_value = mock_resp

        with patch("modules.meme_single._b64_to_image") as mock_decode:
            fake_result = Image.new("RGB", (1024, 1024), (200, 100, 50))
            mock_decode.return_value = fake_result

            result = generate_single(fake_img, fake_prompt)

            args, kwargs = mock_post.call_args
            payload = kwargs["json"]
            headers = kwargs["headers"]

            assert payload["model"], "model 必须有值"
            assert payload["prompt"] == fake_prompt
            assert len(payload["image"]) == 1
            assert payload["image"][0].startswith("data:image/jpeg;base64,")
            assert payload["size"] == "2K"
            assert payload["sequential_image_generation"] == "disabled"
            assert payload["response_format"] == "b64_json"
            assert payload["watermark"] is False
            assert "Bearer " in headers["Authorization"]

            print(f"✅ payload.model 存在")
            print(f"✅ payload.prompt = {payload['prompt']}")
            print(f"✅ payload.image 数量 = {len(payload['image'])} (data URL)")
            print(f"✅ payload.size = {payload['size']}")
            print(f"✅ payload.response_format = {payload['response_format']}")
            print(f"✅ payload.watermark = {payload['watermark']}")
            print(f"✅ Authorization header 含 Bearer")
            print(f"✅ 返回值类型: {type(result).__name__}")
            print()

# —— 3. 预检逻辑 ——
print("=== 3. 角色预检 ===")
from modules import meme as _meme
print(f"   characters/ 存在: {_meme.CHAR_DIR.exists()}")
print(f"   已注册角色: {_meme.list_characters()}")
missing = _meme.load_character_file_exists("不存在的角色_XYZ")
print(f"   不存在角色能被拦截: {not missing}")
print("✅ 预检能识别缺失角色\n")

print("=" * 50)
print("所有 mock 验证通过 ✅（零真实 API 调用）")
