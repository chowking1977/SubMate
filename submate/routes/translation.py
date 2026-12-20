"""翻译与术语表接口：通道列表、翻译入队、离线模型准备、术语 CRUD。"""
from __future__ import annotations

from flask import Blueprint, jsonify

from ..core import db
from ..core.pipeline import JobManager
from ..translate import available_channels
from .common import error, json_body

bp = Blueprint("translation", __name__)


@bp.get("/api/channels")
def channels():
    return jsonify({"channels": available_channels()})


@bp.post("/api/projects/<int:pid>/translate")
def project_translate(pid: int):
    if db.get_project(pid) is None:
        return error("项目不存在", 404)
    body = json_body()
    cfg = db.get_settings()
    channel = str(body.get("channel") or cfg.get("translate_channel") or "none")
    if channel == "none":
        return error("当前通道为「不翻译」，请先在设置页选择翻译通道")
    if channel == "openai-compatible" and cfg.get("online_confirmed") != "1":
        return error("在线通道尚未二次确认", 409, needs_confirm=True)
    if not db.list_segments(pid):
        return error("项目还没有字幕，请先转写", 409)
    job = JobManager.instance().submit("translate", pid, {"channel": channel})
    return jsonify({"job": job}), 202


@bp.post("/api/translate/setup")
def translate_setup():
    body = json_body()
    step = str(body.get("step") or "all")
    if step not in ("download", "convert", "all"):
        return error("step 只能是 download / convert / all")
    job = JobManager.instance().submit("model-setup", None, {"step": step})
    return jsonify({"job": job}), 202


@bp.get("/api/glossary")
def glossary_list():
    return jsonify({"glossary": db.list_glossary()})


@bp.post("/api/glossary")
def glossary_upsert():
    body = json_body()
    source = str(body.get("source") or "").strip()
    target = str(body.get("target") or "").strip()
    if not source or not target:
        return error("source 与 target 都不能为空")
    entry = db.upsert_glossary(source, target, str(body.get("note") or ""))
    return jsonify({"entry": entry}), 201


@bp.delete("/api/glossary/<int:gid>")
def glossary_delete(gid: int):
    if not db.delete_glossary(gid):
        return error("条目不存在", 404)
    return jsonify({"ok": True})
