"""Mock 验证：角色预检 / 模板联动 / 失败格红色标识（零真实 API）。"""
import sys, json
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from unittest.mock import patch, MagicMock
from PIL import Image

results = []
def check(name, ok, detail=""):
    results.append((name, ok, detail))
    tag = "✅" if ok else "❌"
    print(f"{tag} {name}  {detail}")

# —— 1. 角色预检：分镜表有不存在的角色名 → 应拦截 ——
print("\n=== 1. 角色预检 ===")
try:
    from modules import meme
    script_rows = [
        ["打工人小李", "场景A", "老样子！"],
        ["老板_王大锤", "场景B", "什么老样子"],
        ["不存在的角色_XYZ", "场景C", "试试"],
    ]
    needed = [r for r in [row[0] for row in script_rows if row and row[0].strip()]]
    missing = [r for r in needed if not meme.load_character_file_exists(r)]
    check("预检识别不存在的角色", "不存在的角色_XYZ" in missing,
          f"missing={missing}")
    check("存在的角色不出现在 missing 中", "打工人小李" not in missing, f"missing={missing}")
except Exception as e:
    check("预检逻辑不崩", False, str(e))

# —— 2. 模板加载联动四个控件 ——
print("\n=== 2. 模板加载联动 ===")
import app
with open("presets/meme_templates.json", encoding="utf-8") as f:
    tpls = json.load(f)
tpl_name = list(tpls.keys())[0]
rows, style, grid, sub = app.load_template_script(tpl_name)
check(f"模板「{tpl_name}」返回 4 元组", True,
      f"len(rows)={len(rows)}, style={style!r}, grid={grid!r}, sub={sub!r}")
check("rows 是分镜表数据", isinstance(rows, list) and len(rows) == len(tpls[tpl_name]["panels"]),
      f"len(rows)={len(rows)}")
check("grid 是合法布局", grid in ["2x2", "3x3", "1x4", "4x1", "1xN"], f"grid={grid}")
check("subtitle 是合法样式", sub in ["subtitle", "bubble"], f"sub={sub}")

# —— 3. 失败格红色标识（本地真实跑）——
print("\n=== 3. 失败格红色标识 ===")
from modules import caption
gray = Image.new("RGB", (768, 768), (80, 80, 80))
failed = caption.draw_failed_panel(gray, "第1格生成失败")
check("红色标识后分辨率不变", failed.size == gray.size, f"before={gray.size}, after={failed.size}")
check("红色标识已变色", failed.tobytes() != gray.tobytes(), "像素有变化")
# 检查中心像素是否偏红（半透明红 overlay 叠加灰底）
center = failed.getpixel((384, 384))
r, g, b = center[:3]
check("中心像素红色值 > 绿色值", r > g, f"center pixel RGB={center}")

# —— 汇总 ——
print("\n" + "=" * 50)
passed = sum(1 for _, ok, _ in results if ok)
total = len(results)
print(f"通过 {passed}/{total}")
for name, ok, detail in results:
    tag = "✅" if ok else "❌"
    print(f"  {tag} {name}")
