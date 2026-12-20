"""批量队列接口：多文件串行入队、状态查询、全部取消。"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from ..core import db
from ..core.asr import resolve_model
from ..core.pipeline import JobManager, batch_state, submit_batch
from .common import error, json_body

bp = Blueprint("batch", __name__)


@bp.post("/api/batch")
def batch_submit():
    body = json_body()
    paths = body.get("paths")
    if not isinstance(paths, list) or not paths:
        return error("需要 paths 数组")
    cfg = db.get_settings()
    source_lang = str(body.get("source_lang") or cfg.get("source_lang") or "en").lower()
    source_lang = "zh" if source_lang in ("zh", "zh-cn", "cmn", "chinese") else "en"
    result = submit_batch(
        [str(p) for p in paths],
        model_size=resolve_model(source_lang, body.get("model_size")
                                 or cfg.get("asr_model")),
        language="zh" if source_lang == "zh" else str(
            body.get("language") or cfg.get("language") or "en"),
        source_lang=source_lang,
    )
    return jsonify(result), 202


@bp.get("/api/batch")
def batch_get():
    return jsonify(batch_state(request.args.get("batch_id")))


@bp.post("/api/batch/cancel")
def batch_cancel():
    return jsonify({"cancelled": JobManager.instance().cancel_all()})
