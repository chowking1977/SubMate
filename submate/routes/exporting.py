"""导出接口：英文/双语 SRT 与 ASS。"""
from __future__ import annotations

from flask import Blueprint, jsonify

from ..core import db, exporters
from .common import error, json_body, project_and_segments

bp = Blueprint("exporting", __name__)


@bp.post("/api/projects/<int:pid>/export")
def project_export(pid: int):
    project, segments = project_and_segments(pid)
    if project is None:
        return error("项目不存在", 404)
    if not segments:
        return error("没有可导出的字幕")
    body = json_body()
    kind = str(body.get("kind") or "srt_en")
    if kind not in exporters.KINDS:
        return error("kind 只能是 %s" % ", ".join(exporters.KINDS))
    zh_first = str(body.get("order") or db.get_settings()["translate_order"]) == "zh_first"
    out_dir = str(body.get("out_dir") or "").strip() or None
    try:
        info = exporters.export(project, segments, kind, zh_first=zh_first, out_dir=out_dir)
    except (ValueError, OSError) as exc:
        return error(str(exc), 400)
    return jsonify({"export": info})
