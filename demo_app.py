"""Image Studio 公开试用 Demo：只开放「风格渲染」最短路径。

独立入口，不改 app.py / modules/；不保存用户原图，不写图片文件。
运行：python demo_app.py -> http://127.0.0.1:7862
"""

from __future__ import annotations

import json
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import gradio as gr
from PIL import Image, ImageDraw, ImageFont

from modules import style_lab
from modules import stylize
from modules.stylize import StylizeError

BASE_DIR = Path(__file__).parent
SAMPLE_DIR = BASE_DIR / "assets" / "samples"
SAMPLES = [
    ("人像", SAMPLE_DIR / "style_sample_portrait.jpg"),
    ("柯基", SAMPLE_DIR / "style_sample_corgi.jpg"),
    ("湖景", SAMPLE_DIR / "style_sample_lake.jpg"),
]

# 只用非品牌风格名，不出现任何品牌 / 作者名
STYLE_PROMPTS = {
    "古典油画": ("museum-grade classical oil painting, thick impasto and visible "
             "brushstrokes, glazed layers, warm chiaroscuro lighting, rich earthy "
             "palette, canvas texture; avoid flat anime shading, 3D render and "
             "Chinese ink wash"),
    "国风工笔": ("traditional Chinese gongbi painting, fine meticulous linework, "
             "mineral pigments on silk, layered color wash, elegant negative "
             "space, restrained and refined; avoid thick impasto oil paint, "
             "3D render and flat anime shading"),
    "水彩": ("transparent watercolor painting, wet-on-wet washes, layered glazing, "
           "soft blooming edges, visible paper grain, light palette; avoid thick "
           "impasto oil paint and hard-edged digital illustration"),
    "电影感": ("cinematic film still, widescreen composition, anamorphic lens, "
            "teal and orange color grade, volumetric light, shallow depth of "
            "field, photoreal skin texture; avoid illustration line art and "
            "paper brush texture"),
    "赛博朋克": ("cyberpunk neon atmosphere, magenta and cyan rim light, wet "
             "reflective surfaces, dense futuristic city glow, high contrast; "
             "avoid traditional ink wash and classical oil painting"),
}
STYLE_CHOICES = list(STYLE_PROMPTS)
DEFAULT_STYLE = "水彩"
# 公开下拉只展示已验证稳定的 4 个；国风工笔保留在 STYLE_PROMPTS 供内部测试
PUBLIC_STYLE_CHOICES = ["古典油画", "水彩", "电影感", "赛博朋克"]
MODE_CHOICES = ["轻量", "彻底"]
MODE_LABELS = [("轻量：保留姿势和构图，只换画风", "轻量"),
               ("彻底：允许改姿势、构图和场景", "彻底")]
STYLE_REF_LIMIT = 2
COMPOSITION_WORDS = ("姿势", "动作", "转身", "站姿", "坐姿", "躺",
                     "构图", "镜头", "场景", "换一个动作")

DAILY_LIMIT = 40
SESSION_LIMIT = 2
DEMO_USAGE_PATH = Path("data/demo_usage.json")
DEMO_EVENTS_PATH = Path("data/demo_events.jsonl")
DEMO_FEEDBACK_PATH = Path("data/demo_feedback.jsonl")

FEEDBACK_CHOICES = ["选图/选风格", "生成速度", "结果质量", "不知道下一步", "都还好"]
FEEDBACK_MAX = 500
MAX_PIXELS = 12_000_000
MAX_EDGE = 2048
EXTRA_MAX = 120
EXPORT_MAX_EDGE = 2400
EXPORT_DIR = Path(tempfile.gettempdir()) / "image_studio_demo"
EXPORT_TTL = 24 * 3600
_FONT_PATHS = [Path(r"C:\Windows\Fonts\msyh.ttc"),
               Path(r"C:\Windows\Fonts\simhei.ttf")]
EXTRA_BLOCKLIST = ["吉卜力", "宫崎骏", "皮克斯", "迪士尼", "新海诚",
                   "脱衣", "裸体", "色情", "血腥"]

STATUS_IDLE = "等待开始"
STATUS_BUSY = "正在生成，通常需要 20–60 秒…"
STATUS_EMPTY = "请先上传一张图，或点一张示例。"
STATUS_SESSION_OUT = "本次会话的 2 次已用完，刷新页面可重新开始。"
STATUS_DAILY_OUT = "今天的试用额度已用完，明天再来。"
STATUS_STALE = "你换了图，这次结果已丢弃，请重新生成。"
STATUS_NEED_DEEP = "补充里提到换姿势/构图；请把「04 重绘强度」切到「彻底」再生成。"

_USAGE_LOCK = threading.Lock()
_IO_LOCK = threading.Lock()
_EPOCH_LOCK = threading.Lock()
_SESSION_EPOCHS: dict = {}

# 上传前压缩：只在浏览器端做一次，失败也必须放行原文件
UPLOAD_JS = r"""
() => {
  const MAX_EDGE = 1280;
  const QUALITY = 0.78;
  const THRESHOLD = 400 * 1024;

  async function loadSource(file) {
    try {
      return await createImageBitmap(file, { imageOrientation: "from-image" });
    } catch (e) {
      return await new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = () => resolve(img);
        img.onerror = reject;
        img.src = URL.createObjectURL(file);
      });
    }
  }

  async function compress(file) {
    const src = await loadSource(file);
    const w = src.width || src.naturalWidth;
    const h = src.height || src.naturalHeight;
    if (!w || !h) return file;
    const scale = Math.max(w, h) > MAX_EDGE ? MAX_EDGE / Math.max(w, h) : 1;
    const cw = Math.max(1, Math.round(w * scale));
    const ch = Math.max(1, Math.round(h * scale));
    const canvas = document.createElement("canvas");
    canvas.width = cw;
    canvas.height = ch;
    canvas.getContext("2d").drawImage(src, 0, 0, cw, ch);
    if (src.close) { try { src.close(); } catch (e) {} }
    const blob = await new Promise(r => canvas.toBlob(r, "image/jpeg", QUALITY));
    if (!blob || blob.size >= file.size) return file;
    const name = (file.name || "upload").replace(/\.[^.]+$/, "") + ".jpg";
    return new File([blob], name, { type: "image/jpeg", lastModified: Date.now() });
  }

  document.addEventListener("change", async (ev) => {
    const input = ev.target;
    if (!input || input.type !== "file") return;
    if (!input.closest || !input.closest(".upload-container")) return;
    if (input.dataset && input.dataset.isCompressed === "1") {
      delete input.dataset.isCompressed;
      return;
    }
    if (!input.files || !input.files.length) return;
    const file = input.files[0];
    if (!file.type || !file.type.startsWith("image/")) return;
    if (file.size <= THRESHOLD) return;

    ev.preventDefault();
    ev.stopImmediatePropagation();

    let out = file;
    try {
      out = await compress(file);
    } catch (e) {
      out = file;
    }
    try {
      const dt = new DataTransfer();
      dt.items.add(out);
      input.files = dt.files;
      input.dataset.isCompressed = "1";
      input.dataset.compressedBytes = String(out.size || 0);
    } catch (e) { /* 无法替换就交回原文件 */ }
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }, true);
}
"""


# ============================================================
# 额度与读写
# ============================================================

def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _load_usage(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _save_usage(path: Path, data: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _quota_snapshot(path: Path, session_count: int) -> tuple[int, int]:
    """返回（今日已用、今日剩余）；日期变了按 0 已用算。"""
    data = _load_usage(path)
    used = int(data.get("count", 0) or 0) if data.get("date") == _today() else 0
    used = max(0, min(used, DAILY_LIMIT))
    return used, DAILY_LIMIT - used


def _consume_quota(path: Path) -> tuple[bool, str]:
    """原子扣一次额度；跨日期自动重置，用完则拒绝。"""
    with _USAGE_LOCK:
        data = _load_usage(path)
        today = _today()
        used = int(data.get("count", 0) or 0) if data.get("date") == today else 0
        if used >= DAILY_LIMIT:
            return False, STATUS_DAILY_OUT
        _save_usage(path, {"date": today, "count": used + 1})
        return True, ""


def _validate_inputs(image, style_name, session_count, extra_text="",
                     mode="轻量") -> str | None:
    """返回中文拒绝原因；可以生成时返回 None。"""
    if image is None:
        return STATUS_EMPTY
    if style_name not in STYLE_PROMPTS:
        return "这个风格暂未开放，请从「02 选一个基础风格」里选一个。"
    if int(session_count or 0) >= SESSION_LIMIT:
        return STATUS_SESSION_OUT
    reason = _extra_reason(extra_text)
    if reason:
        return reason
    if mode != "彻底" and _wants_composition(extra_text):
        return STATUS_NEED_DEEP
    return None


def _wants_composition(text) -> bool:
    """补充里是否明确要求改姿势/动作/构图/镜头/场景。"""
    t = text or ""
    return any(word in t for word in COMPOSITION_WORDS)


def _style_refs(style_name: str) -> list:
    """优先取去主体质感卡；没有则回退到原风格参考图；失败返回 []。"""
    try:
        refs = style_lab.get_style_refs(style_name, limit=STYLE_REF_LIMIT)
        for ref in refs:
            cards_dir = Path(ref).parent.parent / "texture_cards"
            cards = sorted(cards_dir.glob("*.jpg"))[:STYLE_REF_LIMIT]
            if cards:
                return [str(p) for p in cards]
        return [str(p) for p in refs]
    except Exception:
        return []


def _extra_reason(text) -> str | None:
    """补充描述校验：空通过、命中黑名单/超长返回中文原因。"""
    t = (text or "").strip()
    if not t:
        return None
    for word in EXTRA_BLOCKLIST:
        if word in t:
            return "这句话里有不适合试用版的内容，换个说法再试。"
    if len(t) > EXTRA_MAX:
        return f"补充描述最多 {EXTRA_MAX} 字，请精简一下。"
    return None


def _clean_extra(text) -> str:
    """去掉首尾空白并截断到 120 字；None 当空串。"""
    return (text or "").strip()[:EXTRA_MAX]


def _session_key(request) -> str:
    return getattr(request, "session_hash", "") or "anonymous"


def _get_epoch(request) -> int:
    with _EPOCH_LOCK:
        return _SESSION_EPOCHS.get(_session_key(request), 0)


def _bump_epoch(request) -> int:
    with _EPOCH_LOCK:
        key = _session_key(request)
        _SESSION_EPOCHS[key] = _SESSION_EPOCHS.get(key, 0) + 1
        return _SESSION_EPOCHS[key]


def _append_jsonl(path: Path, payload: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(payload, ensure_ascii=False)
    with _IO_LOCK:
        with path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


def _feedback_payload(choice: str, text: str) -> dict:
    return {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "choice": (choice or "").strip(),
        "text": (text or "").strip()[:FEEDBACK_MAX],
    }


# ============================================================
# 导出（只写系统临时目录，不扣额度、不写事件）
# ============================================================

def _cleanup_exports() -> None:
    """删除导出目录中 24 小时前的旧文件；任何失败都静默跳过。"""
    try:
        if not EXPORT_DIR.is_dir():
            return
        deadline = time.time() - EXPORT_TTL
        for item in EXPORT_DIR.iterdir():
            try:
                if item.is_file() and item.stat().st_mtime < deadline:
                    item.unlink()
            except OSError:
                continue
    except OSError:
        return


def _font(size: int):
    for path in _FONT_PATHS:
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except Exception:
                continue
    return ImageFont.load_default()


def _fit_edge(img: Image.Image, limit: int = EXPORT_MAX_EDGE) -> Image.Image:
    out = img.copy()
    if max(out.size) > limit:
        out.thumbnail((limit, limit), Image.LANCZOS)
    return out


def _export_path(prefix: str) -> Path:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%H%M%S")
    return EXPORT_DIR / f"{prefix}_{stamp}_{uuid4().hex[:6]}.jpg"


def export_result(image, style_name: str = ""):
    """保存成品：返回临时 JPEG 路径；没有图或写入失败返回空更新。"""
    if image is None:
        return gr.update()
    _cleanup_exports()
    try:
        out = _fit_edge(image.convert("RGB"))
        path = _export_path("result")
        out.save(path, format="JPEG", quality=92, optimize=True)
        return str(path)
    except Exception:
        return gr.update()


def export_compare(before, after, style_name: str = "", mode: str = ""):
    """合成原图/成品横向对照图并返回临时 JPEG 路径；缺图返回空更新。"""
    if before is None or after is None:
        return gr.update()
    _cleanup_exports()
    try:
        left = before.convert("RGB")
        right = after.convert("RGB")
        common_h = min(900, max(left.size[1], right.size[1]))

        def _scale(img):
            w, h = img.size
            return img.resize((max(1, round(w * common_h / h)), common_h),
                              Image.LANCZOS)

        left, right = _scale(left), _scale(right)
        pad, gap, header, footer = 24, 24, 72, 48
        width = pad + left.size[0] + gap + right.size[0] + pad
        height = header + common_h + footer
        canvas = Image.new("RGB", (width, height), (247, 244, 238))
        canvas.paste(left, (pad, header))
        right_x = pad + left.size[0] + gap
        canvas.paste(right, (right_x, header))

        draw = ImageDraw.Draw(canvas)
        title = " · ".join(["Image Studio"] +
                           [x for x in (style_name, mode) if x])
        draw.text((pad, 20), title, fill=(46, 58, 68), font=_font(28))
        small = _font(20)
        draw.text((pad + left.size[0] // 2 - 18, header + common_h + 12),
                  "原图", fill=(122, 135, 148), font=small)
        draw.text((right_x + right.size[0] // 2 - 18,
                   header + common_h + 12),
                  "成品", fill=(122, 135, 148), font=small)

        path = _export_path("compare")
        _fit_edge(canvas).save(path, format="JPEG", quality=92, optimize=True)
        return str(path)
    except Exception:
        return gr.update()


def _quota_md(session_count: int) -> str:
    _, left = _quota_snapshot(DEMO_USAGE_PATH, session_count)
    remain = max(0, SESSION_LIMIT - int(session_count or 0))
    return f"今日还剩 {left} / {DAILY_LIMIT} 次 · 本次会话还剩 {remain} / {SESSION_LIMIT} 次"


def _shrink(image: Image.Image) -> Image.Image:
    """超过 1200 万像素时，等比缩到长边 2048，而不是直接拒绝。"""
    w, h = image.size
    if w * h <= MAX_PIXELS:
        return image
    out = image.copy()
    out.thumbnail((MAX_EDGE, MAX_EDGE))
    return out


def _log_event(style_name: str, mode: str, ok: bool, seconds: float) -> None:
    _append_jsonl(DEMO_EVENTS_PATH, {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "style": style_name,
        "mode": mode,
        "ok": bool(ok),
        "seconds": round(float(seconds), 2),
    })


# ============================================================
# 回调
# ============================================================

def _pick_sample(evt: gr.SelectData, request: gr.Request = None):
    """示例点选：只填上传框并复位结果，不触发生成。"""
    index = evt.index
    if isinstance(index, (list, tuple)):
        index = index[0] if index else -1
    if not isinstance(index, int) or index < 0 or index >= len(SAMPLES):
        return tuple(gr.update() for _ in range(7))
    label, path = SAMPLES[index]
    if not path.is_file():
        return tuple(gr.update() for _ in range(7))
    _bump_epoch(request)
    return (str(path),
            f"已选示例：{label}（AI 生成素材，可直接生成）",
            None,
            gr.update(visible=False),
            gr.update(visible=False),
            gr.update(visible=False),
            gr.update(visible=False))


def _reset_on_new_image(request: gr.Request = None):
    """上传新图或清空时：结果、对照、保存入口、重试全部复位，额度不动。"""
    _bump_epoch(request)
    return (None, gr.update(visible=False), STATUS_IDLE, _quota_md(0),
            gr.update(visible=False), gr.update(visible=False),
            gr.update(visible=False))


def generate(image, style_name, mode, session_count,
             extra_text="", request: gr.Request = None):
    """生成一次：返回 10 个值（结果、原图、成品、状态、会话次数、额度行、
    对照行、保存成品、保存对比图、重试按钮）。"""
    session_count = int(session_count or 0)
    reason = _validate_inputs(image, style_name, session_count, extra_text, mode)
    if reason:
        if image is None:
            gr.Warning(STATUS_EMPTY)
        return (gr.update(), gr.update(), gr.update(), reason,
                session_count, _quota_md(session_count), gr.update(visible=False),
                gr.update(visible=False), gr.update(visible=False),
                gr.update(visible=False))

    ok, quota_err = _consume_quota(DEMO_USAGE_PATH)
    if not ok:
        return (gr.update(), gr.update(), gr.update(), quota_err,
                session_count, _quota_md(session_count), gr.update(visible=False),
                gr.update(visible=False), gr.update(visible=False),
                gr.update(visible=False))

    epoch = _get_epoch(request)
    extra = _clean_extra(extra_text)
    refs = _style_refs(style_name)
    img = _shrink(image)
    started = time.time()
    try:
        result = stylize.stylize(img, STYLE_PROMPTS[style_name], extra=extra,
                                 mode=mode, style_refs=refs)
    except StylizeError as e:
        _log_event(style_name, mode, False, time.time() - started)
        return (None, None, None,
                f"生成失败：{e} 可直接再点一次生成。",
                session_count, _quota_md(session_count), gr.update(visible=False),
                gr.update(visible=False), gr.update(visible=False),
                gr.update(visible=True))
    except Exception:
        _log_event(style_name, mode, False, time.time() - started)
        return (None, None, None,
                "生成失败，请稍后再试；也可以先换个风格。可直接再点一次生成。",
                session_count, _quota_md(session_count), gr.update(visible=False),
                gr.update(visible=False), gr.update(visible=False),
                gr.update(visible=True))

    elapsed = time.time() - started
    if _get_epoch(request) != epoch:
        # 用户在生成期间换了图/清了图：丢弃这次结果，不覆盖新输入
        _log_event(style_name, mode, False, elapsed)
        return (gr.skip(), gr.skip(), gr.skip(), STATUS_STALE,
                session_count, _quota_md(session_count), gr.skip(),
                gr.update(visible=False), gr.update(visible=False),
                gr.update(visible=False))

    _log_event(style_name, mode, True, elapsed)
    session_count += 1
    brief = f" · 补充「{extra[:18]}」" if extra else ""
    result_path = export_result(result, style_name)
    compare_path = export_compare(img, result, style_name, mode)
    save_result = (gr.update(value=result_path, visible=True)
                   if isinstance(result_path, str) else gr.update(visible=False))
    save_compare = (gr.update(value=compare_path, visible=True)
                    if isinstance(compare_path, str) else gr.update(visible=False))
    return (result, img, result,
            f"完成 · {style_name} · {mode} · 参考图 {len(refs)} 张{brief} · {elapsed:.1f} 秒",
            session_count, _quota_md(session_count), gr.update(visible=True),
            save_result, save_compare, gr.update(visible=False))


def submit_feedback(choice, text):
    """反馈：必须选一项；文本截断 500 字；只追加一行 JSON。"""
    if (choice or "").strip() not in FEEDBACK_CHOICES:
        return "请先选一个最真实的感受。", gr.update()
    _append_jsonl(DEMO_FEEDBACK_PATH, _feedback_payload(choice, text))
    return "收到，谢谢。你的反馈会进入下一轮修改。", ""


# ============================================================
# 样式
# ============================================================

CUSTOM_CSS = """
:root{
  --is-bg:#F7F4EE; --is-card:#FFFFFF; --is-inner:#FCFAF5;
  --is-line:#E8E2D6; --is-line2:#D9D1C2;
  --is-ink:#2E3A44; --is-ink2:#7A8794;
  --is-accent:#3E8CC9; --is-warm:#E8985A;
}
body, .gradio-container{
  background:var(--is-bg)!important; color:var(--is-ink)!important;
}
.gradio-container{
  font-family:"PingFang SC","Source Han Sans SC","Microsoft YaHei",system-ui,
              -apple-system,"Segoe UI",sans-serif!important;
  font-size:15px!important; line-height:1.65!important;
  width:100%!important; max-width:1180px!important; margin:0 auto!important;
  padding:0 16px 40px!important;
}
footer{ display:none!important; }
/* Gradio 自带 .main 在窄屏会把内容锁到 768px，这里放开，保持 1180 / 900-96 的目标宽度 */
.gradio-container .main.fillable{
  max-width:none!important; margin-left:0!important; margin-right:0!important;
}

/* ---- 顶部 ---- */
.demo_mast{ padding:40px 0 18px; border-bottom:1px solid var(--is-line); margin-bottom:22px; }
.demo_mast_top{ display:flex; align-items:center; justify-content:space-between; gap:12px; }
.demo_kicker{ font-size:12px; letter-spacing:.18em; color:var(--is-ink2); }
.demo_badge{
  font-size:12px; color:var(--is-ink2); border:1px solid var(--is-line2);
  border-radius:999px; padding:5px 12px; background:var(--is-card);
}
.demo_mast h1{ font-size:34px; line-height:1.3; margin:16px 0 8px; color:var(--is-ink); font-weight:600; }
.demo_mast .demo_sub{ margin:0; color:var(--is-ink2); font-size:15px; }
.demo_mast .demo_tip{ margin:10px 0 0; color:var(--is-warm); font-size:13px; }

/* ---- 卡片与分栏 ---- */
.demo_cols{ gap:28px!important; width:100%!important; align-items:stretch!important; }
.demo_cols > .column{ gap:14px!important; min-width:0!important; }
.demo_card{
  background:var(--is-card)!important; border:1px solid var(--is-line)!important;
  border-radius:16px!important; padding:18px 18px 20px!important;
  box-shadow:0 1px 2px rgba(46,58,68,.04)!important;
}
.demo_card h3{ margin:0 0 10px!important; font-size:15px!important; color:var(--is-ink)!important; font-weight:600!important; }
.demo_card .block{ background:var(--is-inner)!important; border-color:var(--is-line)!important; }

/* ---- 主按钮 ---- */
#demo_gen_btn{
  background:var(--is-accent)!important; color:#fff!important; border:none!important;
  height:44px!important; min-height:44px!important; border-radius:12px!important;
  font-size:15px!important; font-weight:600!important; box-shadow:none!important;
}
#demo_gen_btn:hover{ filter:brightness(1.05); }
#demo_fb_btn{
  height:40px!important; min-height:40px!important; border-radius:10px!important;
  background:var(--is-card)!important; color:var(--is-ink)!important;
  border:1px solid var(--is-line2)!important; box-shadow:none!important;
}
#demo_retry{
  height:38px!important; min-height:38px!important; border-radius:10px!important;
  background:var(--is-inner)!important; color:var(--is-ink)!important;
  border:1px solid var(--is-line2)!important; box-shadow:none!important;
  font-size:13px!important;
}
#demo_save_result, #demo_save_compare{
  height:38px!important; min-height:38px!important; border-radius:10px!important;
  background:var(--is-card)!important; color:var(--is-ink)!important;
  border:1px solid var(--is-line2)!important; box-shadow:none!important;
  font-size:13px!important;
}
.demo_save_row{ gap:10px!important; margin-top:2px!important; }

/* ---- 示例图库 ---- */
.demo_samples{ background:transparent!important; border:none!important; box-shadow:none!important; margin:0!important; padding:0!important; }
.demo_samples .grid-container{
  gap:8px!important;
  grid-template-columns:repeat(3,minmax(0,1fr))!important;
  overflow:hidden!important;
}
.demo_samples .thumbnail-lg,
.demo_samples .thumbnail-item{ min-width:0!important; }
.demo_samples .thumbnail-lg{ height:110px!important; border-radius:10px!important; }
.demo_samples .icon-button-wrapper, .demo_samples .upload-container,
.demo_samples .delete-button{ display:none!important; }

/* ---- 空态 ---- */
.demo_empty{
  border:1px dashed var(--is-line2); border-radius:14px; background:var(--is-inner);
  padding:52px 20px; text-align:center; margin-bottom:10px;
}
.demo_empty_t{ font-size:16px; color:var(--is-ink); }
.demo_empty_s{ font-size:13px; color:var(--is-ink2); margin-top:6px; }
.demo_result_col{ display:flex!important; flex-direction:column!important; }
/* 空态时右栏不跟左栏同高拉伸，避免底部一大块白卡 */
.gradio-container .demo_cols .demo_result_col{ align-self:flex-start!important; }
.demo_result_col:has(.demo_result_img img) .demo_empty{ display:none!important; }
.demo_result_col:not(:has(.demo_result_img img)) .demo_empty{
  flex:1!important; display:flex!important; flex-direction:column!important;
  justify-content:center!important; margin-bottom:0!important; min-height:420px!important;
}
.demo_result_col:not(:has(.demo_result_img img)) .demo_result_img{ display:none!important; }
.demo_result_col:not(:has(.demo_result_img img)) .demo_retry_note{ display:none!important; }

/* ---- 对照行 ---- */
.demo_cmp_row{ gap:10px!important; justify-content:center!important; margin-top:6px!important; }
.demo_cmp{ max-width:240px!important; }
.demo_cmp img{ object-fit:contain!important; }

/* ---- 反馈 ---- */
.demo_fb{ margin-top:26px; }
.demo_fb .demo_hint{ font-size:13px; color:var(--is-ink2); }
.demo_note{ font-size:12px; color:var(--is-ink2); margin:0!important; }
.demo_note p{ margin:0!important; }
.demo_quota{ font-size:12px; color:var(--is-ink2); margin:2px 0 0!important; }
.demo_quota p{ margin:0!important; }
.demo_footer{
  margin-top:34px; padding-top:14px; border-top:1px solid var(--is-line);
  font-size:12px; color:var(--is-ink2); display:flex; justify-content:space-between;
  flex-wrap:wrap; gap:8px;
}

/* ---- 窄屏 ---- */
@media (max-width:900px){
  .demo_cols{ flex-direction:column!important; }
  .demo_cols > .column{ width:100%!important; }
  .demo_mast h1{ font-size:26px; }
  .demo_samples .thumbnail-lg{ height:92px!important; }
  .demo_result_col:not(:has(.demo_result_img img)) .demo_empty{
    min-height:320px!important;
  }
}
"""


# ============================================================
# 页面
# ============================================================

with gr.Blocks(title="Image Studio · 试用 Demo") as demo:
    session_count = gr.State(0)

    gr.HTML("""
<div class="demo_mast">
  <div class="demo_mast_top">
    <span class="demo_kicker">IMAGE STUDIO / LIVE</span>
    <span class="demo_badge">PERSONAL PROJECT · 非商业试用</span>
  </div>
  <h1>把一张图，变成另一种画法</h1>
  <p class="demo_sub">选一张图，选一个基础风格，再用一句话补充你想要的质感。</p>
  <p class="demo_tip">这是作品集试用版，只开放风格渲染。完整版本在本地运行。</p>
</div>
""")

    with gr.Row(elem_classes=["demo_cols"]):
        # ---------------- 左栏 ----------------
        with gr.Column(scale=5, elem_classes=["demo_card"]):
            gr.Markdown("### 01 选一张图")
            input_image = gr.Image(type="pil", label="上传图片",
                                   sources=["upload", "clipboard"], buttons=[],
                                   height=260)
            gr.Markdown("上传前会自动压缩到长边 1280；原图仅用于本次生成，不长期保存。",
                        elem_classes=["demo_note"])
            gr.Markdown("AI 生成示例，点一下直接填入上方上传框。",
                        elem_classes=["demo_note"])
            sample_gallery = gr.Gallery(
                value=[str(p) for _, p in SAMPLES if p.is_file()],
                columns=3, height=120, allow_preview=False, interactive=False,
                show_label=False, object_fit="cover",
                elem_classes=["demo_samples"],
            )

            gr.Markdown("### 02 选一个基础风格")
            style_dd = gr.Dropdown(choices=PUBLIC_STYLE_CHOICES,
                                   value=DEFAULT_STYLE,
                                   label=None, show_label=False)
            gr.Markdown("公开试用开放 4 个基础风格（国风工笔内测中）。",
                        elem_classes=["demo_note"])

            gr.Markdown("### 03 一句话补充（可选）")
            extra_prompt = gr.Textbox(
                label=None, show_label=False, lines=2, max_lines=3,
                max_length=EXTRA_MAX,
                placeholder="比如：暖色胶片、低饱和、颗粒感、背景更干净",
                elem_id="demo_extra",
            )
            gr.Markdown("先选基础风格，再用一句话补充质感；不用写提示词公式。",
                        elem_classes=["demo_note"])

            gr.Markdown("### 04 重绘强度")
            mode_radio = gr.Radio(choices=MODE_LABELS, value="轻量",
                                  label=None, show_label=False)
            gr.Markdown("轻量只换画风；想改姿势、构图或场景，请切到「彻底」。",
                        elem_classes=["demo_note"])

            gr.Markdown("请只上传本人或已获授权的图片；试用版不长期保存原图。",
                        elem_classes=["demo_note"])

            gen_btn = gr.Button("生成成品", elem_id="demo_gen_btn")
            retry_btn = gr.Button("用同样设置再试一次", visible=False,
                                  elem_id="demo_retry")
            status_md = gr.Markdown(STATUS_IDLE, elem_classes=["demo_note"])
            quota_md = gr.Markdown(_quota_md(0), elem_classes=["demo_quota"])

        # ---------------- 右栏 ----------------
        with gr.Column(scale=6, elem_classes=["demo_card", "demo_result_col"]):
            gr.HTML("""
<div class="demo_empty">
  <div class="demo_empty_t">成品会出现在这里</div>
  <div class="demo_empty_s">先生成一次，再判断它值不值得继续。</div>
</div>
""")
            result_img = gr.Image(label="成品", type="pil", interactive=False,
                                  buttons=["download"], height=420,
                                  elem_classes=["demo_result_img"])
            with gr.Row(visible=False, elem_classes=["demo_cmp_row"]) as compare_row:
                before_img = gr.Image(label="原图", type="pil", interactive=False,
                                      buttons=[], height=200,
                                      elem_classes=["demo_cmp"])
                after_img = gr.Image(label="成品", type="pil", interactive=False,
                                     buttons=[], height=200,
                                     elem_classes=["demo_cmp"])
            gr.Markdown("不满意可以换风格再试。",
                        elem_classes=["demo_note", "demo_retry_note"])
            with gr.Row(elem_classes=["demo_save_row"]):
                save_result_btn = gr.DownloadButton(
                    "保存成品", visible=False, elem_id="demo_save_result")
                save_compare_btn = gr.DownloadButton(
                    "保存对比图", visible=False, elem_id="demo_save_compare")

    # ---------------- 反馈 ----------------
    with gr.Column(elem_classes=["demo_card", "demo_fb"]):
        gr.Markdown("### 用完后，告诉我哪里最卡")
        gr.Markdown("不需要客套，选一个最真实的感受。",
                    elem_classes=["demo_hint"])
        feedback_choice = gr.Radio(choices=FEEDBACK_CHOICES, label=None,
                                   show_label=False)
        feedback_text = gr.Textbox(label="想保留什么，或最想改什么？",
                                   placeholder="可选，最多 500 字",
                                   lines=3, max_lines=6)
        feedback_btn = gr.Button("提交反馈", elem_id="demo_fb_btn")
        feedback_status = gr.Markdown("", elem_classes=["demo_note"])

    gr.HTML("""
<div class="demo_footer">
  <span>Image Studio · 本地优先的 AI 图片工作流 · 2026</span>
  <span>Demo 仅用于作品集反馈，不承诺商用 SLA。</span>
</div>
""")

    # ---------------- 事件 ----------------
    sample_gallery.select(
        _pick_sample,
        outputs=[input_image, status_md, result_img, compare_row,
                 save_result_btn, save_compare_btn, retry_btn],
        queue=False,
    )
    input_image.upload(_reset_on_new_image,
                       outputs=[result_img, compare_row, status_md, quota_md,
                                save_result_btn, save_compare_btn, retry_btn],
                       queue=False)
    input_image.clear(_reset_on_new_image,
                      outputs=[result_img, compare_row, status_md, quota_md,
                               save_result_btn, save_compare_btn, retry_btn],
                      queue=False)

    gen_outputs = [result_img, before_img, after_img, status_md,
                   session_count, quota_md, compare_row,
                   save_result_btn, save_compare_btn, retry_btn]
    gen_inputs = [input_image, style_dd, mode_radio, session_count, extra_prompt]

    gen_btn.click(lambda: STATUS_BUSY, outputs=[status_md]).then(
        generate, inputs=gen_inputs, outputs=gen_outputs,
    )
    retry_btn.click(lambda: STATUS_BUSY, outputs=[status_md]).then(
        generate, inputs=gen_inputs, outputs=gen_outputs,
    )

    feedback_btn.click(submit_feedback,
                       inputs=[feedback_choice, feedback_text],
                       outputs=[feedback_status, feedback_text],
                       queue=False)


if __name__ == "__main__":
    demo.launch(server_name="127.0.0.1", server_port=7862, share=False,
                show_error=False, css=CUSTOM_CSS, theme=gr.themes.Base(),
                js=UPLOAD_JS, max_file_size="20mb")
