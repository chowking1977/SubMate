"""任务接口：列表、详情、取消、重试。"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from ..core import db
from ..core.pipeline import JobManager
from .common import error

bp = Blueprint("jobs", __name__)


@bp.get("/api/jobs")
def jobs_list():
    limit = request.args.get("limit", type=int) or 50
    return jsonify({"jobs": db.list_jobs(limit=min(max(limit, 1), 200))})


@bp.get("/api/jobs/<int:jid>")
def job_detail(jid: int):
    job = db.get_job(jid)
    if job is None:
        return error("任务不存在", 404)
    return jsonify({"job": job})


@bp.post("/api/jobs/<int:jid>/cancel")
def job_cancel(jid: int):
    return jsonify(JobManager.instance().cancel(jid))


@bp.post("/api/jobs/<int:jid>/retry")
def job_retry(jid: int):
    try:
        job = JobManager.instance().retry(jid)
    except ValueError as exc:
        return error(str(exc), 409)
    return jsonify({"job": job}), 202
