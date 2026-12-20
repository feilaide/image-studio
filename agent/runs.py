"""运行记录：每次创作一个目录，状态与事件全部落盘。

目录结构：
    runs/<run_id>/
        state.json       # 当前完整状态（可重放）
        events.jsonl     # 每次模型调用的流水
        input.png        # 本次输入图（如果有）
        artifacts/       # 中间产物与成品副本
"""

from __future__ import annotations

import json
import shutil
import threading
from datetime import datetime
from pathlib import Path

from PIL import Image


class RunStoreError(Exception):
    """运行记录读写异常，消息为中文。"""


_EVENT_LOCK = threading.Lock()


class RunStore:
    def __init__(self, root: str | Path | None = None):
        self.root = Path(root) if root else Path(__file__).parent.parent / "runs"

    def run_dir(self, run_id: str) -> Path:
        rid = str(run_id or "").strip()
        if not rid or rid in (".", "..") or "/" in rid or "\\" in rid or ".." in rid:
            raise RunStoreError("非法 run_id")
        return self.root / rid

    def create(self, state: dict) -> str:
        data = dict(state or {})
        run_id = str(data.get("run_id") or "")
        if not run_id:
            raise RunStoreError("缺少 run_id，无法创建运行记录。")
        path = self.run_dir(run_id)
        try:
            (path / "artifacts").mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise RunStoreError(f"无法创建运行目录：{e}")
        now = datetime.now().isoformat(timespec="seconds")
        data.setdefault("schema_version", 1)
        data.setdefault("goal", (data.get("brief") or {}).get("goal", ""))
        data.setdefault("brief", {})
        data.setdefault("plan", {"steps": []})
        data.setdefault("status", "pending")
        data.setdefault("cursor", 0)
        data.setdefault("budget", {})
        data.setdefault("mock", False)
        data.setdefault("created_at", now)
        data.setdefault("artifacts", {})
        data.setdefault("error", "")
        self.save(data)
        return run_id

    def save(self, state: dict) -> None:
        data = dict(state or {})
        run_id = str(data.get("run_id") or "")
        if not run_id:
            raise RunStoreError("缺少 run_id，无法保存运行状态。")
        path = self.run_dir(run_id)
        data.setdefault("schema_version", 1)
        # 原子写：先写 tmp 再替换，避免中断留下半个文件
        data["updated_at"] = datetime.now().isoformat(timespec="seconds")
        try:
            path.mkdir(parents=True, exist_ok=True)
            tmp = path / "state.json.tmp"
            tmp.write_text(
                json.dumps(data, ensure_ascii=False, indent=2, default=str),
                encoding="utf-8",
            )
            tmp.replace(path / "state.json")
        except OSError as e:
            raise RunStoreError(f"无法写入运行状态：{e}")

    def load(self, run_id: str) -> dict:
        path = self.run_dir(run_id) / "state.json"
        if not path.is_file():
            raise RunStoreError(f"找不到运行记录：{run_id}")
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise RunStoreError(f"运行记录损坏：{e}")

    def append_event(self, run_id: str, event: dict) -> None:
        path = self.run_dir(run_id)
        source = dict(event or {})
        row = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "event": str(source.get("event", "")),
            "step_id": str(source.get("step_id", "") or ""),
            "status": str(source.get("status", "") or ""),
            "error": str(source.get("error", "") or ""),
        }
        try:
            path.mkdir(parents=True, exist_ok=True)
            with _EVENT_LOCK:
                with (path / "events.jsonl").open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        except OSError:
            # 记流水失败不影响主流程
            return

    def save_input(self, run_id: str, image: Image.Image | None) -> str | None:
        if image is None:
            return None
        path = self.run_dir(run_id) / "input.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        image.convert("RGB").save(path, format="PNG")
        return str(path)

    def artifact_path(self, run_id: str, name: str, ext: str = ".jpg") -> Path:
        folder = self.run_dir(run_id) / "artifacts"
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{name}{ext}"

    def list_recent(self, limit: int = 10) -> list[dict]:
        if not self.root.is_dir():
            return []
        rows = []
        for folder in self.root.iterdir():
            if not folder.is_dir() or folder.name.startswith("."):
                continue
            state_path = folder / "state.json"
            if not state_path.is_file():
                continue
            try:
                state = json.loads(state_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            brief = state.get("brief") or {}
            budget = state.get("budget") or {}
            rows.append({
                "run_id": state.get("run_id", folder.name),
                "created_at": state.get("created_at", ""),
                "goal": brief.get("goal") or state.get("goal", ""),
                "scenario": brief.get("scenario") or state.get("scenario", ""),
                "status": state.get("status", ""),
                "images_used": budget.get("images_used", state.get("images_used", 0)),
                "cost_cny": budget.get("cost_used_cny", state.get("cost_cny", 0)),
                "thumb": state.get("thumb", ""),
            })
        rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return rows[: max(1, int(limit))]

    def copy_to_outputs(self, run_id: str, image: Image.Image, name: str) -> str:
        """成品复制一份到 outputs/，让它进入作品库；失败时返回运行目录里的路径。"""
        project_outputs = Path(__file__).parent.parent / "outputs"
        try:
            project_outputs.mkdir(exist_ok=True)
            target = project_outputs / f"agent_{run_id}_{name}.jpg"
            image.convert("RGB").save(target, quality=95)
            return str(target)
        except OSError:
            fallback = self.artifact_path(run_id, name)
            try:
                image.convert("RGB").save(fallback, quality=95)
                return str(fallback)
            except OSError as e:
                raise RunStoreError(f"成品保存失败：{e}")

    def clear(self, run_id: str) -> None:
        """删除一次运行（只删 runs 下的副本，不动 outputs）。"""
        path = self.run_dir(run_id)
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
