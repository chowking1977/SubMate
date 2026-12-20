"""取消测试：运行中 3 秒内释放、排队中立即取消、失败可重试。"""
from __future__ import annotations

import time

from submate.core.asr import FakeEngine
from submate.core.pipeline import JobManager


def _wait_status(client, jid, statuses, timeout=20.0):
    deadline = time.time() + timeout
    job = None
    while time.time() < deadline:
        job = client.get("/api/jobs/%d" % jid).get_json()["job"]
        if job["status"] in statuses:
            return job
        time.sleep(0.02)
    return job


def test_cancel_running_job_within_three_seconds(client, audio_factory):
    path = audio_factory(180.0, name="cancel_180.wav")
    pid = client.post("/api/projects", json={"media_path": path}).get_json()["project"]["id"]
    manager = JobManager.instance()
    manager.engine_factory = lambda model_size: FakeEngine(model_size=model_size, delay=8.0)

    job = client.post("/api/projects/%d/transcribe" % pid, json={}).get_json()["job"]
    running = _wait_status(client, job["id"], ("running",))
    assert running["status"] == "running"

    t0 = time.time()
    resp = client.post("/api/jobs/%d/cancel" % job["id"])
    assert resp.status_code == 200
    final = _wait_status(client, job["id"], ("cancelled", "failed", "done"), timeout=10)
    elapsed = time.time() - t0
    assert final["status"] == "cancelled", final
    assert elapsed < 3.0, "取消耗时 %.2fs 超过 3 秒" % elapsed
    assert manager.engine is None, "取消后应释放模型"

    project = client.get("/api/projects/%d" % pid).get_json()["project"]
    assert project["status"] != "transcribing"


def test_cancel_queued_job_is_immediate(client, audio_factory):
    path = audio_factory(60.0, name="queue_cancel.wav")
    pid = client.post("/api/projects", json={"media_path": path}).get_json()["project"]["id"]
    manager = JobManager.instance()
    manager.engine_factory = lambda model_size: FakeEngine(model_size=model_size, delay=6.0)

    first = client.post("/api/projects/%d/transcribe" % pid, json={}).get_json()["job"]
    path2 = audio_factory(60.0, name="queue_cancel2.wav")
    pid2 = client.post("/api/projects", json={"media_path": path2}).get_json()["project"]["id"]
    second = client.post("/api/projects/%d/transcribe" % pid2, json={}).get_json()["job"]

    queued = client.get("/api/jobs/%d" % second["id"]).get_json()["job"]
    assert queued["status"] == "queued"
    resp = client.post("/api/jobs/%d/cancel" % second["id"]).get_json()
    assert resp["status"] == "cancelled"
    assert resp["immediate"] is True

    client.post("/api/jobs/%d/cancel" % first["id"])
    _wait_status(client, first["id"], ("cancelled", "failed", "done"))


def test_cancel_finished_job_is_noop(client, wait_job, audio_factory):
    path = audio_factory(6.0, name="cancel_done.wav")
    pid = client.post("/api/projects", json={"media_path": path}).get_json()["project"]["id"]
    job = client.post("/api/projects/%d/transcribe" % pid, json={}).get_json()["job"]
    wait_job(client, job["id"])
    resp = client.post("/api/jobs/%d/cancel" % job["id"]).get_json()
    assert resp["ok"] is True
    assert resp["status"] == "done"
