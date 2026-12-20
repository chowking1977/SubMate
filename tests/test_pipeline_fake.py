"""假引擎管线测试：进度单调、失败回显、重复转写。"""
from __future__ import annotations

import time

import pytest

from submate.core.pipeline import JobManager, create_project_from_path


def test_transcribe_creates_segments_and_reaches_100(client, wait_job, audio_factory):
    path = audio_factory(30.0)
    resp = client.post("/api/projects", json={"media_path": path})
    assert resp.status_code == 201
    pid = resp.get_json()["project"]["id"]
    assert resp.get_json()["project"]["duration"] == pytest.approx(30.0, abs=0.2)

    job = client.post("/api/projects/%d/transcribe" % pid, json={}).get_json()["job"]
    done = wait_job(client, job["id"])
    assert done["status"] == "done", done
    assert done["progress"] == 1.0
    assert done["result"]["segments"] > 0

    detail = client.get("/api/projects/%d" % pid).get_json()
    assert detail["project"]["status"] == "ready"
    assert len(detail["segments"]) == done["result"]["segments"]
    for seg in detail["segments"]:
        assert seg["text"].strip()
        assert seg["end"] > seg["start"]


def test_progress_is_monotonic(env, audio_factory):
    """用带延迟的假引擎采样进度，验证只增不减且收敛到 1.0。"""
    from submate.core.pipeline import JobManager

    path = audio_factory(120.0, name="progress_120.wav")
    project = create_project_from_path(path)
    manager = JobManager.instance()
    manager.start()
    manager.engine_factory = lambda model_size: __import__(
        "submate.core.asr", fromlist=["FakeEngine"]
    ).FakeEngine(model_size=model_size, delay=1.2)
    job = manager.submit("transcribe", project["id"],
                         {"model_size": "base.en", "language": "en"})
    samples = []
    deadline = time.time() + 60
    from submate.core import db
    while time.time() < deadline:
        record = db.get_job(job["id"])
        samples.append(record["progress"])
        if record["status"] in ("done", "failed", "cancelled"):
            break
        time.sleep(0.02)
    manager.stop()
    assert samples == sorted(samples), "进度出现回退"
    assert samples[-1] == 1.0
    assert len([s for s in samples if s > 0]) >= 3


def test_failure_reason_is_stored(client, tmp_path):
    bad = tmp_path / "broken.mp4"
    bad.write_text("this is not a video", encoding="utf-8")
    resp = client.post("/api/projects", json={"media_path": str(bad)})
    if resp.status_code == 201:
        pid = resp.get_json()["project"]["id"]
        job = client.post("/api/projects/%d/transcribe" % pid, json={}).get_json()["job"]
        for _ in range(300):
            record = client.get("/api/jobs/%d" % job["id"]).get_json()["job"]
            if record["status"] in ("failed", "done", "cancelled"):
                break
            time.sleep(0.05)
        assert record["status"] == "failed"
        assert record["error"]
        project = client.get("/api/projects/%d" % pid).get_json()["project"]
        assert project["status"] == "failed"
        assert project["error"]
    else:
        # 探测阶段就失败也算合理：错误必须直接回显
        assert resp.status_code == 400
        assert resp.get_json()["error"]


def test_missing_file_returns_404(client):
    resp = client.post("/api/projects", json={"media_path": "/nope/does-not-exist.mp3"})
    assert resp.status_code == 404
    assert "不存在" in resp.get_json()["error"]


def test_relative_path_rejected(client):
    resp = client.post("/api/projects", json={"media_path": "relative/file.mp3"})
    assert resp.status_code == 400


def test_retranscribe_replaces_segments(client, wait_job, audio_factory):
    path = audio_factory(12.0, name="retranscribe.wav")
    pid = client.post("/api/projects", json={"media_path": path}).get_json()["project"]["id"]
    job = client.post("/api/projects/%d/transcribe" % pid, json={}).get_json()["job"]
    first = wait_job(client, job["id"])
    job2 = client.post("/api/projects/%d/transcribe" % pid, json={}).get_json()["job"]
    second = wait_job(client, job2["id"])
    assert first["result"]["segments"] == second["result"]["segments"]
    detail = client.get("/api/projects/%d" % pid).get_json()
    assert len(detail["segments"]) == second["result"]["segments"]


def test_duplicate_transcribe_conflict(client, audio_factory):
    path = audio_factory(60.0, name="dup.wav")
    from submate.core.asr import FakeEngine
    pid = client.post("/api/projects", json={"media_path": path}).get_json()["project"]["id"]
    JobManager.instance().engine_factory = lambda model_size: FakeEngine(
        model_size=model_size, delay=3.0)
    first = client.post("/api/projects/%d/transcribe" % pid, json={})
    assert first.status_code == 202
    second = client.post("/api/projects/%d/transcribe" % pid, json={})
    assert second.status_code == 409


def test_fake_engine_words_not_duplicated(env, audio_factory):
    """假引擎按 12 词分块产出，不能重复吐出已产出的词。"""
    from submate.core.asr import FakeEngine

    path = audio_factory(20.0, name="fake_engine.wav")
    segments = list(FakeEngine().transcribe(path))
    assert len(segments) > 1
    starts = [word["start"] for seg in segments for word in seg["words"]]
    assert starts == sorted(starts)
    assert len(starts) == len(set(starts))
    for seg in segments:
        assert seg["end"] > seg["start"]
        assert seg["text"].strip()


def test_settings_persist(client):
    resp = client.put("/api/settings", json={"settings": {"max_cps": "18",
                                                          "max_chars_per_line": "40"}})
    assert resp.status_code == 200
    data = client.get("/api/settings").get_json()["settings"]
    assert data["max_cps"] == "18"
    assert data["max_chars_per_line"] == "40"


def test_validation_reflects_settings(client, wait_job, audio_factory):
    path = audio_factory(20.0, name="validation.wav")
    pid = client.post("/api/projects", json={"media_path": path}).get_json()["project"]["id"]
    wait_job(client, client.post("/api/projects/%d/transcribe" % pid,
                                 json={}).get_json()["job"]["id"])
    client.put("/api/settings", json={"settings": {"max_chars_per_line": "12"}})
    detail = client.get("/api/projects/%d" % pid).get_json()
    assert detail["validation"]["summary"]["total"] > 0
