"""Mock 验证 modules.stylize 的请求构造与返回解析逻辑。

不发送任何真实 API 请求，用 unittest.mock.patch 替换 requests.post，
检查 payload 字段是否正确，以及能否正确解析两种返回格式（b64_json / url）。
"""

import base64
import io
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PIL import Image

# —— 准备假图片 ——
fake_img = Image.new("RGB", (200, 200), color=(100, 150, 200))

# —— 假返回图片的 base64（最小合法 JPEG）——
fake_result_img = Image.new("RGB", (1024, 1024), color=(255, 200, 100))
_buf = io.BytesIO()
fake_result_img.save(_buf, format="JPEG")
fake_b64 = base64.b64encode(_buf.getvalue()).decode("ascii")


def _make_mock_response(status_code, json_body):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_body
    resp.text = str(json_body)[:300]
    return resp


def test_request_payload():
    """验证请求体构造正确（字段齐全、值合理）。"""
    from modules.stylize import stylize

    captured = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        captured["timeout"] = timeout
        return _make_mock_response(200, {
            "model": "ep-test",
            "created": 1234567890,
            "data": [{"b64_json": fake_b64, "size": "1024x1024"}],
        })

    with patch("modules.stylize.requests.post", side_effect=fake_post):
        result = stylize(fake_img, "日系动漫", extra="背景加樱花")

    # —— URL ——
    assert "images/generations" in captured["url"], f"URL 错误：{captured['url']}"

    # —— Headers ——
    auth = captured["headers"].get("Authorization", "")
    assert auth.startswith("Bearer "), "Authorization header 格式错误"

    # —— Payload 关键字段 ——
    p = captured["json"]
    assert p["model"], "model 不能为空（应从 ARK_EP_SEEDREAM 读取）"
    assert "日系动漫" in p["prompt"], f"prompt 应包含风格名，实际：{p['prompt'][:50]}"
    # 99 号：只剩一套「标准渲染」口径 —— 重绘成完整画作 + 保住主体身份/姿态
    assert "重绘成一幅完整" in p["prompt"], "标准口径应强调重绘成完整画作（不是滤镜）"
    assert "主体的身份与辨识度要保住" in p["prompt"], "标准口径应强调主体身份保住"
    assert "背景加樱花" in p["prompt"], "补充描述应拼进 prompt"
    assert isinstance(p["image"], list) and len(p["image"]) == 1, "image 应为单元素数组"
    assert p["image"][0].startswith("data:image/jpeg;base64,"), "image 应为 JPEG base64 data URL"
    assert p["size"] == "2K", f"size 应为 2K，实际 {p['size']}"
    assert p["sequential_image_generation"] == "disabled", "应关闭组图，只生成一张"
    assert p["response_format"] == "b64_json", "应返回 base64 直接解析"
    assert p["watermark"] is False, "水印应关闭"

    print(f"✅ 请求体字段全部正确")
    print(f"   URL: {captured['url']}")
    print(f"   model: {p['model']}")
    print(f"   prompt 长度: {len(p['prompt'])} 字符")
    print(f"   image: data URL 长度 {len(p['image'][0])}")
    print(f"   size={p['size']}, sequential_image_generation={p['sequential_image_generation']}, "
          f"response_format={p['response_format']}, watermark={p['watermark']}")


def test_mode_is_single_standard():
    """99 号：取消轻量/彻底 → 传什么 mode 都走同一套标准渲染口径，prompt 完全一致。"""
    from modules.stylize import stylize

    prompts = []

    def fake_post(url, json=None, headers=None, timeout=None):
        prompts.append(json["prompt"])
        return _make_mock_response(200, {
            "model": "ep-test",
            "created": 0,
            "data": [{"b64_json": fake_b64}],
        })

    with patch("modules.stylize.requests.post", side_effect=fake_post):
        stylize(fake_img, "水彩", mode="轻量")
        stylize(fake_img, "水彩", mode="彻底")
        stylize(fake_img, "水彩")

    assert len(prompts) == 3
    assert prompts[0] == prompts[1] == prompts[2], "档位已取消，三种调用应得到同一套 prompt"
    assert "重绘成一幅完整" in prompts[0], "应走标准渲染口径"
    assert "微调" not in prompts[0] and "大胆" not in prompts[0], "不应再出现旧档位文案"

    print("\n✅ 旧「轻量 / 彻底」传参已归一为同一套标准渲染 prompt")


def test_response_b64_json():
    """验证 b64_json 返回格式能正确解析为 PIL.Image。"""
    from modules.stylize import stylize

    def fake_post(url, json=None, headers=None, timeout=None):
        return _make_mock_response(200, {
            "model": "ep-test",
            "created": 0,
            "data": [{"b64_json": fake_b64, "size": "1024x1024"}],
        })

    with patch("modules.stylize.requests.post", side_effect=fake_post):
        result = stylize(fake_img, "水彩")

    assert isinstance(result, Image.Image), f"应返回 PIL.Image，实际 {type(result)}"
    print(f"\n✅ b64_json 返回格式解析成功：{result.size}")


def test_response_url():
    """验证 url 返回格式也能正确解析（mock 掉 requests.get）。"""
    from modules.stylize import stylize

    def fake_post(url, json=None, headers=None, timeout=None):
        return _make_mock_response(200, {
            "model": "ep-test",
            "created": 0,
            "data": [{"url": "https://fake.img/result.jpg", "size": "1024x1024"}],
        })

    # 注意：我们设置了 response_format=b64_json，但以防万一模型还是返回 url 格式，代码也应该能处理
    with patch("modules.stylize.requests.post", side_effect=fake_post), \
         patch("modules.stylize.requests.get") as mock_get:
        # 构造一个假的 get 返回
        get_resp = MagicMock()
        get_resp.status_code = 200
        get_resp.content = _buf.getvalue()
        mock_get.return_value = get_resp
        mock_get.raise_for_status = lambda: None

        result = stylize(fake_img, "水彩")

    assert isinstance(result, Image.Image), f"应返回 PIL.Image，实际 {type(result)}"
    print(f"✅ url 返回格式解析成功（降级路径）：{result.size}")


def test_error_http_401():
    """验证 HTTP 401 错误给出中文提示。"""
    from modules.stylize import stylize, StylizeError

    def fake_post(url, json=None, headers=None, timeout=None):
        return _make_mock_response(401, {"error": {"message": "invalid key"}})

    with patch("modules.stylize.requests.post", side_effect=fake_post):
        try:
            stylize(fake_img, "水彩")
            assert False, "应该抛 StylizeError"
        except StylizeError as e:
            assert "API Key" in str(e) or "无效" in str(e), f"错误信息应包含 HTTP 401 的中文提示，实际：{e}"
            print(f"✅ HTTP 401 错误正确捕获：{e}")


def test_error_content_moderation():
    """验证内容审核拦截给出中文提示。"""
    from modules.stylize import stylize, StylizeError

    def fake_post(url, json=None, headers=None, timeout=None):
        return _make_mock_response(400, {"error": {"message": "图片未通过内容安全审核：含有违规元素"}})

    with patch("modules.stylize.requests.post", side_effect=fake_post):
        try:
            stylize(fake_img, "水彩")
            assert False, "应该抛 StylizeError"
        except StylizeError as e:
            assert "审核" in str(e) or "内容安全" in str(e), f"错误信息应包含审核关键词，实际：{e}"
            print(f"✅ 内容审核拦截正确捕获：{e}")


def test_error_empty_data():
    """验证 data 为空时的错误处理。"""
    from modules.stylize import stylize, StylizeError

    def fake_post(url, json=None, headers=None, timeout=None):
        return _make_mock_response(200, {"model": "ep-test", "data": []})

    with patch("modules.stylize.requests.post", side_effect=fake_post):
        try:
            stylize(fake_img, "水彩")
            assert False, "应该抛 StylizeError"
        except StylizeError as e:
            assert "data" in str(e).lower() or "空" in str(e), f"错误信息应说明 data 为空，实际：{e}"
            print(f"✅ data 为空错误正确捕获：{e}")


def main():
    print("=" * 60)
    print("modules.stylize Mock 验证（不发送真实 API 请求）")
    print("=" * 60)
    print()

    test_request_payload()
    test_mode_is_single_standard()
    test_response_b64_json()
    test_response_url()
    test_error_http_401()
    test_error_content_moderation()
    test_error_empty_data()

    print()
    print("=" * 60)
    print("🎉 全部 Mock 验证通过 ✅")
    print("=" * 60)


if __name__ == "__main__":
    main()
