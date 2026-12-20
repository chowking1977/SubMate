"""翻译与术语表接口：通道列表、翻译入队、离线模型准备、术语 CRUD。"""
from __future__ import annotations

from flask import Blueprint, jsonify

from ..core import db
from ..core.pipeline import JobManager
from ..translate import (
    available_channels, ct2_opus, direction_for, get_translator,
)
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
    if channel == "ct2-opus":
        direction = direction_for(db.get_project(pid).get("source_lang"))
        status = get_translator(channel, cfg, direction=direction).is_ready()
        if not status.get("ready"):
            # 未就绪就不入队，直接告诉用户缺什么、去哪里准备
            return error(
                "离线翻译模型还没准备好（%s）：%s" % (direction, status.get("detail")),
                409, needs_setup=True, channel=channel, direction=direction,
                setup=ct2_opus.setup_status(direction=direction),
            )
    if not db.list_segments(pid):
        return error("项目还没有字幕，请先转写", 409)
    job = JobManager.instance().submit("translate", pid, {"channel": channel})
    return jsonify({"job": job}), 202


@bp.get("/api/translate/setup")
def translate_setup_status():
    """两个方向的准备状态；setup 保留为默认方向（en-zh）以兼容旧前端。"""
    setups = ct2_opus.all_setup_status()
    return jsonify({"setup": setups["en-zh"], "setups": setups})


@bp.post("/api/translate/setup")
def translate_setup():
    body = json_body()
    step = str(body.get("step") or "all")
    if step not in ("download", "convert", "all"):
        return error("step 只能是 download / convert / all")
    direction = ct2_opus.normalize_direction(body.get("direction"))
    status = ct2_opus.setup_status(direction=direction)
    missing = ct2_opus.missing_deps(step)
    if missing:
        # 依赖不齐时提前拦下，避免任务失败后只剩一句“未转换”
        return error(
            "缺少离线翻译依赖：%s。请先运行 %s（转换依赖 torch，约 2 GB）；%s"
            % ("、".join(missing), ct2_opus.INSTALL_HINT,
               ct2_opus.manual_hint(direction)),
            409, needs_deps=True, missing_deps=missing, direction=direction,
            install_hint=ct2_opus.INSTALL_HINT, setup=status,
        )
    job = JobManager.instance().submit("model-setup", None,
                                       {"step": step, "direction": direction})
    return jsonify({"job": job, "setup": status, "direction": direction}), 202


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
