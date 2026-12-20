"""字幕校验规则测试。"""
from __future__ import annotations

from submate.core.validate import summarize, validate_segments


def seg(sid, start, end, text, idx=None):
    return {"id": sid, "idx": idx if idx is not None else sid, "start": start,
            "end": end, "text": text, "translation": ""}


def codes(issues):
    return [i["code"] for i in issues]


def test_empty_text_detected():
    issues = validate_segments([seg(1, 0, 2, "  ")])
    assert "empty_text" in codes(issues)
    assert issues[0]["severity"] == "error"


def test_line_width_and_count():
    issues = validate_segments([seg(1, 0, 3, "x" * 45 + "\nsecond line\nthird line")])
    assert "line_too_long" in codes(issues)
    assert "too_many_lines" in codes(issues)


def test_cps_high():
    issues = validate_segments([seg(1, 0, 1.0, "This line has way too many characters")])
    assert "cps_too_high" in codes(issues)


def test_duration_limits():
    issues = validate_segments([seg(1, 0, 0.2, "Hi"), seg(2, 0.3, 12.0, "Long hold")])
    found = codes(issues)
    assert "duration_too_short" in found
    assert "duration_too_long" in found


def test_overlap_detected():
    issues = validate_segments([seg(1, 0, 3, "First cue"), seg(2, 2.5, 5, "Second cue")])
    overlap = [i for i in issues if i["code"] == "overlap"]
    assert len(overlap) == 1
    assert overlap[0]["segment_id"] == 2
    assert overlap[0]["prev_segment_id"] == 1


def test_negative_and_reversed_time():
    issues = validate_segments([seg(1, -1.0, -0.5, "Bad"), seg(2, 5, 4, "Backwards")])
    found = codes(issues)
    assert "negative_time" in found
    assert "end_before_start" in found


def test_clean_segments_have_no_issue():
    issues = validate_segments([seg(1, 0, 2.5, "A short clean line.")])
    assert issues == []


def test_summary_counts_and_jump_ids():
    issues = validate_segments([
        seg(1, 0, 1.0, "x" * 60),
        seg(2, 0.5, 1.0, "short overlap"),
    ])
    summary = summarize(issues)
    assert summary["total"] == len(issues)
    assert summary["errors"] >= 1
    assert 1 in summary["segment_ids"]
    assert "by_code" in summary
