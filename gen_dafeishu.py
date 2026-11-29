"""生成「大飞鼠」（Faker 形象）元素图：seedream 图生图，双参考定脸与大尾巴。

用法：python gen_dafeishu.py
- 参考1 assets/dafeishu_closed.jpg：标准闭嘴版，定脸部与身体；
- 参考2 assets/dafeishu_tail.jpg：挂件版，定蓬松卷曲大尾巴；
- 单个角色、纯白背景，闭嘴抿唇、不露牙齿；
- elements.save_element 同名更新（覆盖旧图、保留 created_at），缩到 720 长边存 PNG。
"""

from pathlib import Path

from PIL import Image
from dotenv import load_dotenv

from modules.elements import save_element
from modules.image_providers import generate_image

BASE = Path(__file__).parent
load_dotenv(BASE / ".env")

ELEMENT_NAME = "大飞鼠"
ELEMENT_DESC = "电竞梗吉祥物（Faker 形象）：灰色毛绒飞鼠，黑色贝雷帽+圆框眼镜，抽象大鼻子、闭嘴抿唇不露牙，蓬松大尾巴。"

PROMPT = (
    "参考图中的灰色毛绒飞鼠，生成同一个角色的单个全身定妆图，居中、纯白背景。"
    "保持它拟人化的抽象人脸，而不是动物尖嘴："
    "突出的灰色圆润大鼻子带两个鼻孔，鼻子下方人中处有几个细小灰点，"
    "圆框眼镜后面是两只向上看的呆萌圆眼睛，浅灰白色脸颊斑块和下巴灰色椭圆小块都要保留。"
    "嘴巴闭着，上下嘴唇自然抿合、协调地收成一条深色厚唇线，"
    "上唇略呈平缓的M形、下唇圆润饱满，双唇之间没有缝隙，"
    "绝不张开、绝不露出任何牙齿或门牙。"
    "头戴黑色毛绒贝雷帽、帽顶有小绒球，头顶两只小耳朵、粉色内耳；"
    "圆胖的灰色毛绒身体、白色肚皮，背后一条蓬松卷曲的大尾巴，"
    "两只短小的手臂垂在身侧，下面两只小圆脚。"
    "画面里只有这一个角色，不要绿色鳄鱼、不要彩色纸屑，"
    "高品质3D毛绒挂件质感，柔和均匀打光，细节清晰，"
    "禁止多余肢体、禁止文字水印、禁止脏乱背景。"
)


def main() -> None:
    ref_face = Image.open(BASE / "assets" / "dafeishu_closed.jpg")
    ref_tail = Image.open(BASE / "assets" / "dafeishu_tail.jpg")
    img = generate_image("seedream", PROMPT, refs=[ref_face, ref_tail], size="1440x2160")
    elem = save_element(ELEMENT_NAME, ELEMENT_DESC, img)
    print("已更新：", elem)


if __name__ == "__main__":
    main()
