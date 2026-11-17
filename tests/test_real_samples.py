"""真实素材自动调色测试脚本

遍历 samples/ 目录下的全部 .jpg 图片，逐张调用：
  1) modules.ark_client.analyze_image  → 获取 AI 诊断 + 6 个调色参数
  2) modules.color_adjust.adjust       → 产出调色结果图

结果图保存到 outputs/，文件名格式为「原文件名_调色.jpg」。

失败策略：单张失败不中断全部测试，记录错误后继续下一张。
配置来源：.env（ARK_API_KEY / ARK_BASE_URL / ARK_EP_VISION），不硬编码任何密钥。
"""

from __future__ import annotations

import json
import sys
import traceback
from datetime import datetime
from pathlib import Path

# —— 确保项目根目录在 sys.path 中，以便 import modules ——
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PIL import Image

from modules.ark_client import analyze_image, ArkVisionError
from modules.color_adjust import adjust

# —— 路径配置 ——
SAMPLES_DIR = PROJECT_ROOT / "samples"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"


def run_one(image_path: Path) -> dict:
    """对单张图片走完整链路，返回结果 dict（含状态、参数、诊断、输出路径或错误）。"""
    result = {
        "文件": image_path.name,
        "状态": None,        # "成功" / "失败"
        "诊断": None,
        "建议滤镜": None,
        "参数": {},
        "输出路径": None,
        "错误": None,
    }

    # 1) 打开图片
    try:
        img = Image.open(image_path)
        img.load()  # 确保文件已读入内存，可以立即关闭原文件句柄
    except Exception as e:
        result["状态"] = "失败"
        result["错误"] = f"图片打开失败：{e}"
        return result

    # 2) AI 分析
    try:
        params = analyze_image(img)
    except ArkVisionError as e:
        result["状态"] = "失败"
        result["错误"] = f"AI 分析失败：{e}"
        return result
    except Exception as e:
        result["状态"] = "失败"
        result["错误"] = f"AI 分析异常：{e}\n{traceback.format_exc()}"
        return result

    # 提取 6 个调色参数
    adjust_params = {
        "brightness":  params.get("brightness", 0),
        "contrast":    params.get("contrast", 0),
        "saturation":  params.get("saturation", 0),
        "temperature": params.get("temperature", 0),
        "sharpness":   params.get("sharpness", 0),
        "vignette":    params.get("vignette", 0),
    }
    result["诊断"] = params.get("诊断", "")
    result["建议滤镜"] = params.get("建议滤镜", "")
    result["参数"] = adjust_params

    # 3) 本地调色
    try:
        out_img = adjust(img, **adjust_params)
    except Exception as e:
        result["状态"] = "失败"
        result["错误"] = f"本地调色失败：{e}\n{traceback.format_exc()}"
        return result

    # 4) 保存到 outputs/
    stem = image_path.stem
    out_path = OUTPUTS_DIR / f"{stem}_调色.jpg"
    try:
        out_img.save(out_path, format="JPEG", quality=92)
    except Exception as e:
        result["状态"] = "失败"
        result["错误"] = f"结果图保存失败：{e}"
        return result

    result["状态"] = "成功"
    result["输出路径"] = str(out_path)
    return result


def main():
    # —— 前置检查 ——
    if not SAMPLES_DIR.is_dir():
        print(f"[错误] samples 目录不存在：{SAMPLES_DIR}")
        sys.exit(1)

    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

    # 收集所有 .jpg 文件（含子目录，大小写不敏感）
    images = sorted(
        p for p in SAMPLES_DIR.rglob("*")
        if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg")
    )
    if not images:
        print(f"[错误] samples 目录下未找到 .jpg 文件。")
        sys.exit(1)

    print(f"=== 真实素材自动调色测试 ===")
    print(f"测试时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"样本数量：{len(images)}")
    print(f"输出目录：{OUTPUTS_DIR}")
    print()

    # —— 逐张执行 ——
    all_results = []
    success_count = 0
    fail_count = 0

    for idx, img_path in enumerate(images, 1):
        print(f"[{idx}/{len(images)}] 处理：{img_path.name}")
        r = run_one(img_path)
        all_results.append(r)

        if r["状态"] == "成功":
            success_count += 1
            p = r["参数"]
            print(f"  ✓ 诊断：{r['诊断']}")
            print(f"  ✓ 建议滤镜：{r['建议滤镜']}")
            print(f"  ✓ 参数：亮度={p['brightness']} 对比度={p['contrast']} "
                  f"饱和度={p['saturation']} 色温={p['temperature']} "
                  f"锐化={p['sharpness']} 暗角={p['vignette']}")
            print(f"  ✓ 输出：{r['输出路径']}")
        else:
            fail_count += 1
            print(f"  ✗ 错误：{r['错误']}")
        print()

    # —— 汇总 ——
    print("=" * 60)
    print(f"测试汇总：成功 {success_count} / 失败 {fail_count} / 总计 {len(images)}")
    print("=" * 60)

    # 把完整结果写成 JSON，方便后续测试报告引用
    report_path = OUTPUTS_DIR / f"_test_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump({
            "测试时间": datetime.now().isoformat(),
            "样本数": len(images),
            "成功数": success_count,
            "失败数": fail_count,
            "详细结果": all_results,
        }, f, ensure_ascii=False, indent=2)
    print(f"\n详细测试报告已保存：{report_path}")

    # 非零退出码（有失败）
    sys.exit(0 if fail_count == 0 else 2)


if __name__ == "__main__":
    main()
