"""本地调色引擎：全部基于 Pillow + numpy 离线运行，不消耗 API 额度。"""

import numpy as np
from PIL import Image, ImageEnhance


def _temperature(img: Image.Image, t: int) -> Image.Image:
    """色温：t>0 偏暖（加红减蓝），t<0 偏冷。"""
    arr = np.asarray(img).astype(np.float32)
    k = t / 100
    arr[..., 0] *= 1 + 0.25 * k
    arr[..., 2] *= 1 - 0.25 * k
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def _vignette(img: Image.Image, v: int) -> Image.Image:
    """暗角：画面四周压暗，中心不受影响。"""
    arr = np.asarray(img).astype(np.float32)
    h, w = arr.shape[:2]
    y, x = np.ogrid[:h, :w]
    dist = np.sqrt(((x - w / 2) / (w / 2)) ** 2 + ((y - h / 2) / (h / 2)) ** 2)
    mask = 1 - (v / 100) * 0.7 * np.clip(dist, 0, 1)
    arr *= mask[..., None]
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def adjust(img: Image.Image, brightness=0, contrast=0, saturation=0,
           temperature=0, sharpness=0, vignette=0) -> Image.Image:
    """对图片执行调色，参数范围均为 -100~100（锐化、暗角为 0~100）。"""
    img = img.convert("RGB")
    if brightness:
        img = ImageEnhance.Brightness(img).enhance(1 + brightness / 100)
    if contrast:
        img = ImageEnhance.Contrast(img).enhance(1 + contrast / 100)
    if saturation:
        img = ImageEnhance.Color(img).enhance(1 + saturation / 100)
    if temperature:
        img = _temperature(img, temperature)
    if sharpness:
        img = ImageEnhance.Sharpness(img).enhance(1 + sharpness / 50)
    if vignette:
        img = _vignette(img, vignette)
    return img
