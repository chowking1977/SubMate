"""系统级接口：页面、健康检查、设置、文件对话框、运行信息。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request, send_from_directory

from ..config import (
    APP_NAME, ASR_MODELS, LANG_PRESETS, MEDIA_EXTS, VERSION,
    data_dir, exports_dir, models_dir,
)
from ..core import audio, db
from ..core.asr import engine_status, resolve_model
from ..translate import available_channels
from .common import error, json_body, truthy

PKG_DIR = Path(__file__).resolve().parent.parent

bp = Blueprint("system", __name__)

PICK_SCRIPT = r"""
import json
try:
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    files = filedialog.askopenfilenames(
        title="选择媒体文件",
        filetypes=[("媒体文件", "*.mp3 *.wav *.m4a *.aac *.flac *.mp4 *.mkv *.mov *.ogg"),
                   ("所有文件", "*.*")],
    )
    root.destroy()
    print(json.dumps({"paths": list(files)}))
except Exception as exc:
    print(json.dumps({"error": str(exc)}))
"""


@bp.get("/")
def index():
    return send_from_directory(str(PKG_DIR / "templates"), "index.html")


@bp.get("/api/health")
def health():
    cfg = db.get_settings()
    try:
        ffmpeg = audio.ffmpeg_exe()
    except Exception as exc:
        ffmpeg = "unavailable: %s" % exc
    return jsonify({
        "ok": True,
        "app": APP_NAME,
        "version": VERSION,
        "port": current_app.config.get("SUBMATE_PORT"),
        "data_dir": str(data_dir()),
        "models_dir": str(models_dir()),
        "export_dir": str(exports_dir()),
        "ffmpeg": ffmpeg,
        "asr_models": list(ASR_MODELS),
        "presets": LANG_PRESETS,
        "engine": engine_status(resolve_model(cfg.get("source_lang"), cfg.get("asr_model")),
                                cfg.get("source_lang")),
        "media_exts": list(MEDIA_EXTS),
        "channels": [c["channel"] for c in available_channels(cfg)],
    })


@bp.get("/api/settings")
def get_settings():
    cfg = db.get_settings()
    if cfg.get("openai_api_key"):
        cfg["openai_api_key_set"] = "1"
    return jsonify({
        "settings": cfg,
        "presets": LANG_PRESETS,
        "engine": engine_status(resolve_model(cfg.get("source_lang"), cfg.get("asr_model")),
                                cfg.get("source_lang")),
        "channels": available_channels(cfg),
    })


@bp.put("/api/settings")
def put_settings():
    body = json_body()
    values = body.get("settings") if isinstance(body.get("settings"), dict) else body
    current = db.get_settings()
    target = str(values.get("translate_channel") or current["translate_channel"])
    switching_online = (
        target == "openai-compatible"
        and current.get("translate_channel") != "openai-compatible"
        and current.get("online_confirmed") != "1"
    )
    if switching_online and not truthy(body.get("confirm_online")):
        return error(
            "启用在线翻译通道需要二次确认：字幕文本将发送到所配置的服务端",
            409, needs_confirm=True, channel=target,
        )
    if target == "openai-compatible" and truthy(body.get("confirm_online")):
        values["online_confirmed"] = "1"
    if target != "openai-compatible":
        # 关闭在线通道后清掉确认标记，下次启用需要重新确认
        values["online_confirmed"] = "0"
    cfg = db.set_settings(values)
    return jsonify({"settings": cfg, "channels": available_channels(cfg)})


@bp.post("/api/system/pick-file")
def pick_file():
    """尝试用原生对话框选文件；不可用时前端回退为路径输入。"""
    if os.environ.get("SUBMATE_NO_DIALOG") == "1":
        return jsonify({"ok": False, "unsupported": True, "reason": "已禁用原生对话框"})
    try:
        proc = subprocess.run(
            [sys.executable, "-c", PICK_SCRIPT],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
    except Exception as exc:
        return jsonify({"ok": False, "unsupported": True, "reason": str(exc)})
    lines = proc.stdout.decode("utf-8", "replace").strip().splitlines()
    payload = {}
    if lines:
        try:
            payload = json.loads(lines[-1])
        except ValueError:
            payload = {}
    if payload.get("paths"):
        return jsonify({"ok": True, "paths": payload["paths"]})
    return jsonify({
        "ok": False, "unsupported": True,
        "reason": payload.get("error") or "当前环境无法打开文件对话框",
    })


@bp.get("/api/system/info")
def system_info():
    return jsonify({
        "data_dir": str(data_dir()),
        "models_dir": str(models_dir()),
        "export_dir": str(exports_dir()),
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "engine": os.environ.get("SUBMATE_ENGINE", "whisper"),
        "dialog": os.environ.get("SUBMATE_NO_DIALOG") != "1",
        "started_at": current_app.config.get("SUBMATE_STARTED_AT", time.time()),
    })
