"""项目接口：登记、详情、删除、转写入队。"""
from __future__ import annotations

from pathlib import Path

from flask import Blueprint, jsonify, request

from ..config import ASR_MODELS
from ..core import db
from ..core.pipeline import JobManager, create_project_from_path
from .common import (
    error, float_setting, int_setting, json_body, project_and_segments,
    validation_payload,
)

bp = Blueprint("projects", __name__)


@bp.get("/api/projects")
def projects_list():
    return jsonify({"projects": db.list_projects()})


@bp.post("/api/projects")
def projects_create():
    body = json_body()
    path = str(body.get("media_path") or body.get("path") or "").strip().strip('"')
    if not path:
        return error("需要 media_path（本地绝对路径）")
    if not Path(path).expanduser().is_absolute():
        return error("请提供本机绝对路径，例如 D:\\\\media\\\\talk.mp4")
    try:
        project = create_project_from_path(
            path, name=body.get("name"),
            asr_model=str(body.get("model_size") or db.get_settings()["asr_model"]),
        )
    except FileNotFoundError as exc:
        return error(str(exc), 404)
    except (ValueError, RuntimeError) as exc:
        return error(str(exc), 400)
    return jsonify({"project": project}), 201


@bp.get("/api/projects/<int:pid>")
def project_detail(pid: int):
    project, segments = project_and_segments(pid)
    if project is None:
        return error("项目不存在", 404)
    cfg = db.get_settings()
    return jsonify({
        "project": project,
        "segments": segments,
        "validation": validation_payload(segments, cfg),
        "settings": {
            "max_chars_per_line": int_setting(cfg, "max_chars_per_line", 42),
            "max_lines": int_setting(cfg, "max_lines", 2),
            "max_cps": float_setting(cfg, "max_cps", 20),
        },
    })


@bp.patch("/api/projects/<int:pid>")
def project_patch(pid: int):
    body = json_body()
    if db.get_project(pid) is None:
        return error("项目不存在", 404)
    name = body.get("name")
    project = db.update_project(pid, **({"name": name} if name else {}))
    return jsonify({"project": project})


@bp.delete("/api/projects/<int:pid>")
def project_delete(pid: int):
    if not db.delete_project(pid):
        return error("项目不存在", 404)
    return jsonify({"ok": True})


@bp.post("/api/projects/<int:pid>/transcribe")
def project_transcribe(pid: int):
    project = db.get_project(pid)
    if project is None:
        return error("项目不存在", 404)
    body = json_body()
    cfg = db.get_settings()
    model_size = str(body.get("model_size") or cfg.get("asr_model") or "base.en")
    if model_size not in ASR_MODELS:
        return error("不支持的模型档位：%s" % model_size)
    for job in db.list_jobs(limit=100):
        if job["project_id"] == pid and job["kind"] == "transcribe" \
                and job["status"] in ("queued", "running"):
            return error("该项目已有转写任务在进行", 409, job_id=job["id"])
    job = JobManager.instance().submit("transcribe", pid, {
        "model_size": model_size,
        "language": str(body.get("language") or cfg.get("language") or "en"),
    })
    return jsonify({"job": job}), 202
