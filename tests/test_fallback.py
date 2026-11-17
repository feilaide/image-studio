"""失败路径验证：确认 ai_auto_tune 异常时返回 gr.update() 而非全 0 滑块。

原理：用 unittest.mock.patch 把 ark_client.analyze_image 替换成抛 ArkVisionError 的假函数，
然后直接调用 ai_auto_tune(img)，检查返回值结构是否正确：
  - 前 6 个元素应该是 gr.update()（Gradio 用于"不更新组件"的哨兵值）
  - 第 7 个元素（out_img）应该也是 gr.update()
  - 第 8 个元素（诊断）应该是以 "❌ AI 自动调色失败" 开头的字符串
"""

import sys
from pathlib import Path
from unittest.mock import patch

# —— 确保项目根目录在 sys.path ——
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import gradio as gr
from PIL import Image

# 在 import app 之前 patch，让它使用我们的假函数
from modules.ark_client import ArkVisionError

# 准备一个假图片
fake_img = Image.new("RGB", (100, 100), color=(128, 128, 128))


def test_failure_returns_gr_update():
    """验证 ai_auto_tune 失败时返回 gr.update() 而非全 0。"""
    with patch("app.ark_client.analyze_image", side_effect=ArkVisionError("模拟 API Key 无效")):
        # 动态 import app（确保能访问到 patched 模块）
        if "app" in sys.modules:
            del sys.modules["app"]
        import importlib
        import app as app_module
        importlib.reload(app_module)

        result = app_module.ai_auto_tune(fake_img)

    assert len(result) == 8, f"返回值数量应该是 8，实际是 {len(result)}"

    slider_results = result[:6]
    out_img_result = result[6]
    diagnosis_result = result[7]

    # —— 6 个滑块都应该是 gr.update() 哨兵 ——
    all_gr_update = all(isinstance(v, type(gr.update())) for v in slider_results)
    # 或者直接用 gr.update() 返回的 Update 类型判断
    try:
        from gradio.update import Update
        all_gr_update = all(isinstance(v, Update) for v in slider_results)
    except ImportError:
        pass

    print(f"=== 失败路径验证 ===")
    print(f"返回值总数：{len(result)} (期望 8)")
    print(f"前 6 个元素类型：{[type(v).__name__ for v in slider_results]}")
    print(f"out_img 类型：{type(out_img_result).__name__}")
    print(f"诊断内容：{diagnosis_result}")
    print()

    # 核心断言
    assert all_gr_update, f"6 个滑块应该全部是 gr.update()，实际类型：{[type(v).__name__ for v in slider_results]}"
    assert isinstance(out_img_result, type(gr.update())), f"结果图应该是 gr.update()，实际是 {type(out_img_result).__name__}"
    assert isinstance(diagnosis_result, str), "诊断应该是字符串"
    assert "❌ AI 自动调色失败" in diagnosis_result, "诊断应该包含错误标记"
    assert "模拟 API Key 无效" in diagnosis_result, "诊断应该包含原始错误信息"

    print("✅ 失败路径验证通过：滑块保留原值、结果图保留上次输出、只有诊断框更新错误信息")
    return True


if __name__ == "__main__":
    test_failure_returns_gr_update()
