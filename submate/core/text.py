"""文本与时间轴工具。"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def ensure_monotonic(items: List[Dict[str, Any]], min_dur: float = 0.05
                     ) -> List[Dict[str, Any]]:
    """时间轴单调不重叠：后一条起点不早于前一条终点。"""
    out: List[Dict[str, Any]] = []
    for item in items:
        start = float(item["start"])
        end = float(item["end"])
        if out:
            prev_end = out[-1]["end"]
            if start < prev_end:
                start = prev_end
            if end < start + min_dur:
                end = start + min_dur
        if end <= start:
            end = start + max(min_dur, 0.2)
        item = dict(item)
        item["start"] = round(start, 3)
        item["end"] = round(end, 3)
        out.append(item)
    return out


def shift_items(items: List[Dict[str, Any]], delta: float,
                clamp_zero: bool = True) -> List[Dict[str, Any]]:
    out = []
    for item in items:
        start = float(item["start"]) + delta
        end = float(item["end"]) + delta
        if clamp_zero:
            if start < 0:
                end = max(0.0, end - start)
                start = 0.0
        item = dict(item)
        item["start"] = round(start, 3)
        item["end"] = round(max(end, start + 0.05), 3)
        out.append(item)
    return out


def srt_time(seconds: float) -> str:
    if seconds < 0:
        seconds = 0.0
    total_ms = int(round(seconds * 1000))
    h, rem = divmod(total_ms, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)


def ass_time(seconds: float) -> str:
    if seconds < 0:
        seconds = 0.0
    total_cs = int(round(seconds * 100))
    h, rem = divmod(total_cs, 360_000)
    m, rem = divmod(rem, 6_000)
    s, cs = divmod(rem, 100)
    return "%d:%02d:%02d.%02d" % (h, m, s, cs)


def ass_escape(text: str) -> str:
    lines = [ln.strip() for ln in text.replace("\r", "").split("\n")]
    body = "\\N".join([ln for ln in lines if ln])
    body = body.replace("{", "\\{").replace("}", "\\}")
    return body


def srt_clean(text: str) -> str:
    return "\n".join(ln.strip() for ln in text.replace("\r", "").split("\n") if ln.strip())


def cjk_ratio(text: str) -> float:
    """中文字符占比（用于回填校验）。"""
    stripped = [c for c in text if not c.isspace()]
    if not stripped:
        return 0.0
    return len(CJK_RE.findall(text)) / len(stripped)


def cjk_count(text: str) -> int:
    return len(CJK_RE.findall(text))


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\u3000", " ")).strip()
