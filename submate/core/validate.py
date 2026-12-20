"""字幕校验：空文本 / 时长 / CPS / 行宽 / 重叠，供编辑器实时提示与跳转。"""
from __future__ import annotations

from typing import Any, Dict, List

from .textseg import char_count, cps

CODES = (
    "empty_text", "text_too_long", "too_many_lines", "line_too_long",
    "duration_too_short", "duration_too_long", "cps_too_high",
    "overlap", "negative_time", "end_before_start",
)

SEVERITY = {
    "empty_text": "error",
    "text_too_long": "error",
    "too_many_lines": "error",
    "line_too_long": "error",
    "duration_too_short": "warn",
    "duration_too_long": "warn",
    "cps_too_high": "warn",
    "overlap": "error",
    "negative_time": "error",
    "end_before_start": "error",
}


def validate_segments(segments: List[Dict[str, Any]], max_chars: int = 42,
                      max_lines: int = 2, max_cps: float = 20.0,
                      min_duration: float = 0.5, max_duration: float = 8.0
                      ) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    ordered = sorted(segments, key=lambda s: (s.get("idx", 0), s.get("start", 0)))

    def add(seg: Dict[str, Any], code: str, detail: str, **extra: Any) -> None:
        issues.append({
            "segment_id": seg.get("id"),
            "idx": seg.get("idx"),
            "code": code,
            "severity": SEVERITY.get(code, "warn"),
            "detail": detail,
            **extra,
        })

    prev = None
    for seg in ordered:
        text = (seg.get("text") or "").strip()
        start = float(seg.get("start") or 0)
        end = float(seg.get("end") or 0)
        duration = end - start
        if not text:
            add(seg, "empty_text", "字幕文本为空")
        if start < 0:
            add(seg, "negative_time", "开始时间为负", start=start)
        if end < start:
            add(seg, "end_before_start", "结束早于开始", start=start, end=end)
        if text:
            lines = [ln for ln in text.split("\n")]
            if len(lines) > max_lines:
                add(seg, "too_many_lines", "行数 %d 超过 %d" % (len(lines), max_lines))
            for ln in lines:
                if char_count(ln) > max_chars:
                    add(seg, "line_too_long",
                        "行宽 %d 字符超过 %d" % (char_count(ln), max_chars),
                        chars=char_count(ln))
            if char_count(text) > max_chars * max_lines:
                add(seg, "text_too_long",
                    "总字符 %d 超过 %d" % (char_count(text), max_chars * max_lines))
            value = cps(text, duration)
            if value > max_cps:
                add(seg, "cps_too_high",
                    "CPS %.1f 超过 %.1f" % (value, max_cps), cps=round(value, 2))
        if 0 < duration < min_duration:
            add(seg, "duration_too_short",
                "时长 %.2fs 短于 %.2fs" % (duration, min_duration),
                duration=round(duration, 3))
        if duration > max_duration:
            add(seg, "duration_too_long",
                "时长 %.2fs 超过 %.2fs" % (duration, max_duration),
                duration=round(duration, 3))
        if prev is not None and start < float(prev.get("end") or 0) - 1e-6:
            add(seg, "overlap",
                "与上一条（#%s）重叠 %.2fs" % (
                    prev.get("idx"), float(prev.get("end") or 0) - start),
                prev_segment_id=prev.get("id"))
        prev = seg
    return issues


def summarize(issues: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_code: Dict[str, int] = {}
    for issue in issues:
        by_code[issue["code"]] = by_code.get(issue["code"], 0) + 1
    return {
        "total": len(issues),
        "errors": len([i for i in issues if i["severity"] == "error"]),
        "warnings": len([i for i in issues if i["severity"] == "warn"]),
        "by_code": by_code,
        "segment_ids": sorted({i["segment_id"] for i in issues if i["segment_id"]}),
    }
