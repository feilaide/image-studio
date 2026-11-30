"""v30 真实端到端测试（用户已授权，仅消耗 1 张 seedream 生图额度）。

链路：一句话想法 + 补充 -> 真实 AI 写终版提示词（方舟 chat，不耗生图额度）
      -> 竖版 3:4 真实生图（耗 1 张）-> 存 outputs 供检查。
"""

import time
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

import app  # noqa: E402

IDEA = "蓝粉渐变卷发的灵娃娃格温，温柔浅笑，身穿蓝粉绣金冠军裙，手持幻彩大剪刀，全身定妆"
EXTRA = "配色克制，以人物为主，装饰做减法，光效不要太满"

# 第一步：真实 AI 写终版提示词
prompt = app._design_ai_prompt("role", None, IDEA, EXTRA)
print("=== 终版提示词 ===\n" + prompt + "\n")

# 第二步：真实生图，竖版 3:4
img = app._design_gen(prompt, None, "1536x2048")
out = Path("outputs") / f"v30_real_{time.strftime('%H%M%S')}.png"
img.save(out)
print("saved", out, img.size)
