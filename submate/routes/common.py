"""路由公共工具：JSON 解析、错误响应、字段读取、校验封装。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from flask import jsonify, request

from ..core import db, validate


def json_body() -> Dict[str, Any]:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def error(message: str, status: int = 400, **extra: Any):
    payload = {"error": message}
    payload.update(extra)
    return jsonify(payload), status


def truthy(value: Any) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def int_setting(cfg: Dict[str, str], key: str, default: int) -> int:
    try:
        return int(float(cfg.get(key, default)))
    except (TypeError, ValueError):
        return default


def float_setting(cfg: Dict[str, str], key: str, default: float) -> float:
    try:
        return float(cfg.get(key, default))
    except (TypeError, ValueError):
        return default


def validation_payload(segments: List[Dict[str, Any]],
                       cfg: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    cfg = cfg or db.get_settings()
    issues = validate.validate_segments(
        segments,
        max_chars=int_setting(cfg, "max_chars_per_line", 42),
        max_lines=int_setting(cfg, "max_lines", 2),
        max_cps=float_setting(cfg, "max_cps", 20),
    )
    return {"issues": issues, "summary": validate.summarize(issues)}


def project_and_segments(pid: int) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    project = db.get_project(pid)
    if project is None:
        return None, []
    return project, db.list_segments(pid)
