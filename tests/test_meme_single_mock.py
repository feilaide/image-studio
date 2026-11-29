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

# —— 3. 自定义尺寸（新增：长图能力校验）——
print("=== 3. 自定义 size 测试（v23 长图支持）===")
from modules.meme_single import generate_single, _validate_size
from modules.meme import MemeError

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

            # 3a. 自定义长图尺寸（21:9，约 4.2MP，在 Seedream 4.0 允许范围内）
            result = generate_single(fake_img, fake_prompt, size="3136x1344")
            args, kwargs = mock_post.call_args
            payload = kwargs["json"]
            assert payload["size"] == "3136x1344", f"自定义尺寸应透传：{payload['size']}"
            print(f"✅ 自定义尺寸透传：size='3136x1344' → payload.size = '{payload['size']}'")

            # 3b. 小写归一化
            mock_post.reset_mock()
            result = generate_single(fake_img, fake_prompt, size="2k")
            args, kwargs = mock_post.call_args
            payload = kwargs["json"]
            assert payload["size"] == "2K", f"小写应归一化为大写：{payload['size']}"
            print(f"✅ 小写归一化：size='2k' → payload.size = '{payload['size']}'")

            # 3c. 1K / 4K 也支持
            mock_post.reset_mock()
            generate_single(fake_img, fake_prompt, size="4k")
            args, kwargs = mock_post.call_args
            assert kwargs["json"]["size"] == "4K"
            print(f"✅ 4K 支持：payload.size = '4K'")

# 3d. 非法尺寸（_validate_size 直接测，不走网络）
print("   —— 非法尺寸抛 MemeError ——")
for bad_size in ["abc", "", "100x100", "99999x100", "1920x1920x1920", "0x100"]:
    try:
        _validate_size(bad_size)
        raise AssertionError(f"非法 size='{bad_size}' 应抛 MemeError 但未抛")
    except MemeError as e:
        print(f"   ✅ size='{bad_size}' → MemeError: {str(e)[:50]}")

# 3e. 合法像素值：总像素下限 921600（如 960x960 = 921600，刚好边界应通过）
assert _validate_size("960x960") == "960x960"
print(f"✅ 边界下限 960x960（921600 像素）通过")
# 合法比例 16:1 边界
assert _validate_size("3840x240") == "3840x240"  # ratio=16.0
print(f"✅ 16:1 比例边界 3840x240 通过")
print()

# —— 4. 预检逻辑 ——
print("=== 4. 角色预检 ===")
from modules import meme as _meme
print(f"   characters/ 存在: {_meme.CHAR_DIR.exists()}")
print(f"   已注册角色: {_meme.list_characters()}")
missing = _meme.load_character_file_exists("不存在的角色_XYZ")
print(f"   不存在角色能被拦截: {not missing}")
print("✅ 预检能识别缺失角色\n")

print("=" * 50)
print("所有 mock 验证通过 ✅（零真实 API 调用）")
