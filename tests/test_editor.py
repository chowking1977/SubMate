"""字幕编辑器测试：改文本/时间、合并/拆分/删除/插入、微调、全局偏移、校验跳转、大项目性能。"""
from __future__ import annotations

import time

import pytest

from submate.core import db


@pytest.fixture()
def project_with_cues(client, wait_job, audio_factory):
    path = audio_factory(40.0, name="editor.wav")
    pid = client.post("/api/projects", json={"media_path": path}).get_json()["project"]["id"]
    wait_job(client, client.post("/api/projects/%d/transcribe" % pid,
                                 json={}).get_json()["job"]["id"])
    segments = client.get("/api/projects/%d" % pid).get_json()["segments"]
    assert len(segments) >= 3
    return pid, segments


def test_edit_text_and_persist(client, project_with_cues):
    pid, segments = project_with_cues
    sid = segments[0]["id"]
    resp = client.patch("/api/projects/%d/segments/%d" % (pid, sid),
                        json={"text": "Edited text.", "translation": "编辑后的文本"})
    assert resp.status_code == 200
    seg = resp.get_json()["segment"]
    assert seg["text"] == "Edited text."
    assert seg["translation"] == "编辑后的文本"
    reloaded = client.get("/api/projects/%d" % pid).get_json()["segments"]
    assert reloaded[0]["text"] == "Edited text."


def test_edit_time_and_validation(client, project_with_cues):
    pid, segments = project_with_cues
    sid = segments[0]["id"]
    resp = client.patch("/api/projects/%d/segments/%d" % (pid, sid),
                        json={"start": 1.0, "end": 1.1})
    assert resp.status_code == 200
    codes = [i["code"] for i in resp.get_json()["validation"]["issues"]]
    assert "duration_too_short" in codes or "cps_too_high" in codes


def test_invalid_time_rejected(client, project_with_cues):
    pid, segments = project_with_cues
    sid = segments[0]["id"]
    resp = client.patch("/api/projects/%d/segments/%d" % (pid, sid),
                        json={"start": 5.0, "end": 4.0})
    assert resp.status_code == 409


def test_merge_two_segments(client, project_with_cues):
    pid, segments = project_with_cues
    ids = [segments[0]["id"], segments[1]["id"]]
    before = len(segments)
    resp = client.post("/api/projects/%d/segments/merge" % pid, json={"ids": ids})
    assert resp.status_code == 200
    data = resp.get_json()
    assert len(data["segments"]) == before - 1
    merged = data["segment"]
    assert merged["start"] == pytest.approx(segments[0]["start"], abs=1e-3)
    assert merged["end"] == pytest.approx(segments[1]["end"], abs=1e-3)
    assert segments[0]["text"].split("\n")[0] in merged["text"]
    assert [s["idx"] for s in data["segments"]] == list(range(len(data["segments"])))


def test_split_segment(client, project_with_cues):
    pid, segments = project_with_cues
    target = segments[0]
    before = len(segments)
    resp = client.post("/api/projects/%d/segments/split" % pid, json={"id": target["id"]})
    assert resp.status_code == 200
    data = resp.get_json()
    assert len(data["segments"]) == before + 1
    left, right = data["segments"][0], data["segments"][1]
    assert left["end"] == pytest.approx(right["start"], abs=1e-3)
    assert left["text"] and right["text"]
    assert left["start"] == pytest.approx(target["start"], abs=1e-3)


def test_split_requires_two_words(client, project_with_cues):
    pid, segments = project_with_cues
    sid = segments[0]["id"]
    client.patch("/api/projects/%d/segments/%d" % (pid, sid), json={"text": "Word"})
    resp = client.post("/api/projects/%d/segments/split" % pid, json={"id": sid})
    assert resp.status_code == 409


def test_delete_segment_renumbers(client, project_with_cues):
    pid, segments = project_with_cues
    sid = segments[1]["id"]
    before = len(segments)
    resp = client.delete("/api/projects/%d/segments/%d" % (pid, sid))
    assert resp.status_code == 200
    data = resp.get_json()
    assert len(data["segments"]) == before - 1
    assert [s["idx"] for s in data["segments"]] == list(range(before - 1))
    assert sid not in [s["id"] for s in data["segments"]]


def test_insert_segment_after(client, project_with_cues):
    pid, segments = project_with_cues
    anchor = segments[1]
    resp = client.post("/api/projects/%d/segments/insert" % pid,
                       json={"after_id": anchor["id"], "start": anchor["end"] + 0.1,
                             "end": anchor["end"] + 1.5, "text": "Inserted cue."})
    assert resp.status_code == 201
    data = resp.get_json()
    idx = [s["id"] for s in data["segments"]].index(data["segment"]["id"])
    assert idx == 2
    assert data["segments"][2]["text"] == "Inserted cue."


def test_insert_at_head_when_no_anchor(client):
    path = None
    _ = path
    pid = db.create_project("empty", "/tmp/empty.mp3", 10)["id"]
    resp = client.post("/api/projects/%d/segments/insert" % pid,
                       json={"start": 0, "end": 1.0, "text": "Head cue"})
    assert resp.status_code == 201
    assert resp.get_json()["segments"][0]["text"] == "Head cue"


def test_nudge_50ms(client, project_with_cues):
    pid, segments = project_with_cues
    sid = segments[0]["id"]
    original = segments[0]
    resp = client.post("/api/projects/%d/segments/nudge" % pid,
                       json={"ids": [sid], "delta_ms": 50, "target": "both"})
    assert resp.status_code == 200
    updated = [s for s in resp.get_json()["segments"] if s["id"] == sid][0]
    assert updated["start"] == pytest.approx(original["start"] + 0.05, abs=1e-3)
    assert updated["end"] == pytest.approx(original["end"] + 0.05, abs=1e-3)
    resp = client.post("/api/projects/%d/segments/nudge" % pid,
                       json={"ids": [sid], "delta_ms": -50, "target": "start"})
    updated = [s for s in resp.get_json()["segments"] if s["id"] == sid][0]
    assert updated["start"] == pytest.approx(original["start"], abs=1e-3)
    assert updated["end"] == pytest.approx(original["end"] + 0.05, abs=1e-3)


def test_global_offset(client, project_with_cues):
    pid, segments = project_with_cues
    resp = client.post("/api/projects/%d/offset" % pid, json={"delta_ms": 1000})
    assert resp.status_code == 200
    updated = {s["id"]: s for s in resp.get_json()["segments"]}
    for seg in segments:
        assert updated[seg["id"]]["start"] == pytest.approx(seg["start"] + 1.0, abs=1e-3)
    resp = client.post("/api/projects/%d/offset" % pid, json={"delta_ms": -5000})
    starts = [s["start"] for s in resp.get_json()["segments"]]
    assert min(starts) == pytest.approx(0.0, abs=1e-3)


def test_validation_jump_payload(client, project_with_cues):
    pid, segments = project_with_cues
    sid = segments[0]["id"]
    client.patch("/api/projects/%d/segments/%d" % (pid, sid),
                 json={"text": "x" * 60})
    data = client.get("/api/projects/%d/validation" % pid).get_json()
    assert sid in data["summary"]["segment_ids"]
    assert data["summary"]["errors"] >= 1


def test_large_project_1079_segments_is_responsive(client):
    """1079 条字幕：读取、单条保存、校验响应时间都要可接受（真实计时）。"""
    pid = db.create_project("big", "/tmp/big.mp3", 3600)["id"]
    items = []
    for i in range(1079):
        start = i * 3.0
        items.append({"start": start, "end": start + 2.4,
                      "text": "Line %d of the large project sample." % i})
    db.replace_segments(pid, items)

    t0 = time.perf_counter()
    detail = client.get("/api/projects/%d" % pid).get_json()
    read_ms = (time.perf_counter() - t0) * 1000
    assert len(detail["segments"]) == 1079
    assert read_ms < 2000

    sid = detail["segments"][500]["id"]
    t0 = time.perf_counter()
    resp = client.patch("/api/projects/%d/segments/%d" % (pid, sid),
                        json={"text": "Updated line"})
    patch_ms = (time.perf_counter() - t0) * 1000
    assert resp.status_code == 200
    assert patch_ms < 2000

    t0 = time.perf_counter()
    validation = client.get("/api/projects/%d/validation" % pid).get_json()
    validate_ms = (time.perf_counter() - t0) * 1000
    assert validation["summary"]["total"] >= 0
    assert validate_ms < 2000
    print("1079 条：读取 %.0fms / 保存 %.0fms / 校验 %.0fms" % (read_ms, patch_ms, validate_ms))
