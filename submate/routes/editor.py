"""字幕编辑接口：改文本/时间、合并/拆分/删除/插入、微调、全局偏移、校验。"""
from __future__ import annotations

from flask import Blueprint, jsonify

from ..core import db
from ..core.text import shift_items
from .common import error, json_body, validation_payload

bp = Blueprint("editor", __name__)


def editor_payload(pid: int, segment=None, status: int = 200):
    segments = db.list_segments(pid)
    return jsonify({
        "segment": segment,
        "segments": segments,
        "validation": validation_payload(segments),
    }), status


@bp.patch("/api/projects/<int:pid>/segments/<int:sid>")
def segment_patch(pid: int, sid: int):
    project = db.get_project(pid)
    if project is None:
        return error("项目不存在", 404)
    if db.get_segment(pid, sid) is None:
        return error("字幕不存在", 404)
    body = json_body()
    fields = {}
    if "text" in body:
        fields["text"] = str(body.get("text") or "")
    if "translation" in body:
        fields["translation"] = str(body.get("translation") or "")
    for key in ("start", "end"):
        if key in body:
            try:
                fields[key] = round(float(body[key]), 3)
            except (TypeError, ValueError):
                return error("%s 必须是数字（秒）" % key)
    if "start" in fields and "end" in fields and fields["end"] <= fields["start"]:
        return error("结束时间必须晚于开始时间", 409)
    duration = float(project["duration"] or 0)
    if duration > 0 and "end" in fields and fields["end"] > duration + 0.5:
        fields["end"] = round(duration, 3)
    segment = db.update_segment(pid, sid, **fields)
    return editor_payload(pid, segment)


@bp.delete("/api/projects/<int:pid>/segments/<int:sid>")
def segment_delete(pid: int, sid: int):
    if db.get_project(pid) is None:
        return error("项目不存在", 404)
    if not db.delete_segment(pid, sid):
        return error("字幕不存在", 404)
    return editor_payload(pid)


@bp.post("/api/projects/<int:pid>/segments/insert")
def segment_insert(pid: int):
    if db.get_project(pid) is None:
        return error("项目不存在", 404)
    body = json_body()
    segments = db.list_segments(pid)
    after_id = body.get("after_id")
    if after_id in (None, 0):
        after_idx = -1
        default_start = 0.0
    else:
        target = next((s for s in segments if s["id"] == int(after_id)), None)
        if target is None:
            return error("after_id 不存在", 404)
        after_idx = target["idx"]
        default_start = float(target["end"])
    try:
        start = float(body.get("start", default_start))
        end = float(body.get("end", start + 2.0))
    except (TypeError, ValueError):
        return error("start/end 必须是数字")
    if end <= start:
        return error("结束时间必须晚于开始时间", 409)
    segment = db.insert_segment(pid, after_idx, start, end, str(body.get("text") or ""))
    return editor_payload(pid, segment, 201)


@bp.post("/api/projects/<int:pid>/segments/merge")
def segment_merge(pid: int):
    if db.get_project(pid) is None:
        return error("项目不存在", 404)
    body = json_body()
    ids = body.get("ids") or ([body["id"]] if body.get("id") else [])
    if not isinstance(ids, list) or len(ids) < 2:
        return error("合并至少需要两条字幕")
    segments = db.list_segments(pid)
    picked = [s for s in segments if s["id"] in {int(i) for i in ids}]
    picked.sort(key=lambda s: s["idx"])
    if len(picked) < 2:
        return error("字幕不存在", 404)
    first = picked[0]
    text = " ".join(
        " ".join((s["text"] or "").split("\n")).strip()
        for s in picked if (s["text"] or "").strip()
    )
    translation = "".join((s["translation"] or "").strip() for s in picked)
    db.update_segment(pid, first["id"], start=first["start"],
                      end=max(s["end"] for s in picked),
                      text=text, translation=translation)
    for seg in picked[1:]:
        db.delete_segment(pid, seg["id"])
    return editor_payload(pid, db.get_segment(pid, first["id"]))


@bp.post("/api/projects/<int:pid>/segments/split")
def segment_split(pid: int):
    if db.get_project(pid) is None:
        return error("项目不存在", 404)
    body = json_body()
    sid = body.get("id")
    segment = db.get_segment(pid, int(sid)) if sid else None
    if segment is None:
        return error("字幕不存在", 404)
    text = " ".join((segment["text"] or "").split("\n")).strip()
    if not text:
        return error("空字幕无法拆分", 409)
    words = text.split(" ")
    if len(words) < 2:
        return error("只有一个词，无法拆分", 409)
    at = body.get("char_index")
    if at is None:
        split_at = max(1, len(words) // 2)
    else:
        try:
            target = int(at)
        except (TypeError, ValueError):
            return error("char_index 必须是整数")
        acc, split_at = 0, 1
        for i, word in enumerate(words[:-1], start=1):
            acc += len(word) + 1
            split_at = i
            if acc >= target:
                break
    left = " ".join(words[:split_at])
    right = " ".join(words[split_at:])
    total = max(1, len(text))
    ratio = len(left) / total
    start, end = float(segment["start"]), float(segment["end"])
    mid = round(start + (end - start) * ratio, 3)
    mid = min(max(mid, start + 0.05), end - 0.05)
    db.update_segment(pid, segment["id"], text=left, translation="", end=mid)
    new_seg = db.insert_segment(pid, segment["idx"], mid, end, right)
    return editor_payload(pid, new_seg)


@bp.post("/api/projects/<int:pid>/segments/nudge")
def segment_nudge(pid: int):
    """±50ms 微调：target = start / end / both。"""
    if db.get_project(pid) is None:
        return error("项目不存在", 404)
    body = json_body()
    try:
        delta = float(body.get("delta_ms", 0)) / 1000.0
    except (TypeError, ValueError):
        return error("delta_ms 必须是数字")
    target = str(body.get("target") or "both")
    if target not in ("start", "end", "both"):
        return error("target 只能是 start / end / both")
    ids = body.get("ids")
    wanted = {int(i) for i in ids} if isinstance(ids, list) and ids else None
    for seg in db.list_segments(pid):
        if wanted and seg["id"] not in wanted:
            continue
        start = round(float(seg["start"]) + (delta if target in ("start", "both") else 0), 3)
        end = round(float(seg["end"]) + (delta if target in ("end", "both") else 0), 3)
        start = max(0.0, start)
        if end <= start:
            end = round(start + 0.05, 3)
        db.update_segment(pid, seg["id"], start=start, end=end)
    return editor_payload(pid)


@bp.post("/api/projects/<int:pid>/offset")
def project_offset(pid: int):
    """全局时间偏移：影响所有字幕。"""
    if db.get_project(pid) is None:
        return error("项目不存在", 404)
    body = json_body()
    try:
        delta = float(body.get("delta_ms", 0)) / 1000.0
    except (TypeError, ValueError):
        return error("delta_ms 必须是数字")
    segments = db.list_segments(pid)
    items = [{"id": s["id"], "start": s["start"], "end": s["end"],
              "text": s["text"], "translation": s["translation"]} for s in segments]
    db.bulk_set_segments(pid, shift_items(items, delta))
    return editor_payload(pid)


@bp.get("/api/projects/<int:pid>/validation")
def project_validation(pid: int):
    if db.get_project(pid) is None:
        return error("项目不存在", 404)
    return jsonify(validation_payload(db.list_segments(pid)))
