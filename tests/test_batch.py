"""批量队列测试：20 文件串行、单失败不影响后续、不覆盖同名、重试与取消。"""
from __future__ import annotations

import shutil
import time
from pathlib import Path

from submate.core import db


def _wait_batch(client, expected, timeout=120):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        state = client.get("/api/batch").get_json()
        last = state["items"]
        statuses = [item["status"] for item in last]
        if statuses and all(s in ("done", "failed", "cancelled") for s in statuses) \
                and len([s for s in statuses if s in ("done", "failed")]) >= expected:
            return last
        time.sleep(0.1)
    return last


def test_batch_twenty_files_serial(client, audio_factory, tmp_path):
    folder = tmp_path / "batch20"
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for i in range(20):
        src = Path(audio_factory(3.0, name="batch_src.wav"))
        target = folder / ("clip_%02d.wav" % (i + 1))
        shutil.copyfile(src, target)
        paths.append(str(target))

    resp = client.post("/api/batch", json={"paths": paths})
    assert resp.status_code == 202
    batch = resp.get_json()
    assert len(batch["items"]) == 20

    items = _wait_batch(client, 20)
    assert len([i for i in items if i["status"] == "done"]) == 20, items

    jobs = [client.get("/api/jobs/%d" % item["job_id"]).get_json()["job"] for item in items]
    spans = sorted((j["started_at"], j["finished_at"]) for j in jobs if j["started_at"])
    for (s1, e1), (s2, e2) in zip(spans, spans[1:]):
        assert e1 <= s2 + 0.05, "任务出现并发执行"

    detail = client.get("/api/projects").get_json()["projects"]
    assert len(detail) == 20
    names = {p["name"] for p in detail}
    assert len(names) == 20
    assert all(p["status"] == "ready" for p in detail)
    total_segments = sum(p["segment_count"] for p in detail)
    assert total_segments >= 20


def test_batch_same_filename_does_not_overwrite(client, audio_factory, tmp_path):
    a = tmp_path / "dir_a"
    b = tmp_path / "dir_b"
    a.mkdir()
    b.mkdir()
    src = Path(audio_factory(2.0, name="same_src.wav"))
    shutil.copyfile(src, a / "lecture.wav")
    shutil.copyfile(src, b / "lecture.wav")
    client.post("/api/batch", json={"paths": [str(a / "lecture.wav"), str(b / "lecture.wav")]})
    _wait_batch(client, 2)
    projects = client.get("/api/projects").get_json()["projects"]
    names = sorted(p["name"] for p in projects)
    assert names == ["lecture", "lecture (2)"]
    paths = sorted(p["media_path"] for p in projects)
    assert len(set(paths)) == 2


def test_batch_single_failure_does_not_block(client, audio_factory, tmp_path):
    good1 = audio_factory(2.0, name="ok1.wav")
    good2 = audio_factory(2.0, name="ok2.wav")
    broken = tmp_path / "broken.wav"
    broken.write_text("not audio at all", encoding="utf-8")
    resp = client.post("/api/batch", json={"paths": [good1, str(broken), good2]})
    items = resp.get_json()["items"]
    assert len(items) == 3

    deadline = time.time() + 60
    fetched = []
    while time.time() < deadline:
        fetched = client.get("/api/batch").get_json()["items"]
        if all(i["status"] in ("done", "failed", "cancelled") for i in fetched):
            break
        time.sleep(0.1)
    statuses = {Path(i["media_path"]).name: i["status"] for i in fetched}
    assert statuses["ok1.wav"] == "done"
    assert statuses["ok2.wav"] == "done"
    failed = [i for i in fetched if i["status"] == "failed"]
    assert len(failed) == 1
    assert failed[0]["error"]


def test_batch_retry_after_failure(client, audio_factory, tmp_path):
    good = audio_factory(2.0, name="retry_good.wav")
    broken = tmp_path / "retry_broken.wav"
    broken.write_text("junk", encoding="utf-8")
    client.post("/api/batch", json={"paths": [str(broken), good]})
    deadline = time.time() + 60
    while time.time() < deadline:
        items = client.get("/api/batch").get_json()["items"]
        if all(i["status"] in ("done", "failed", "cancelled") for i in items):
            break
        time.sleep(0.1)
    failed = [i for i in items if i["status"] == "failed"][0]
    resp = client.post("/api/jobs/%d/retry" % failed["job_id"])
    assert resp.status_code == 202
    new_job = resp.get_json()["job"]
    assert new_job["id"] != failed["job_id"]


def test_batch_path_validation(client):
    resp = client.post("/api/batch", json={"paths": []})
    assert resp.status_code == 400
    resp = client.post("/api/batch", json={"paths": ["/missing/file.mp3"]})
    items = resp.get_json()["items"]
    assert items[0]["status"] == "failed"
    assert "不存在" in items[0]["error"]


def test_batch_cancel_all(client, audio_factory):
    paths = [audio_factory(2.0, name="cancel_%d.wav" % i) for i in range(3)]
    from submate.core.asr import FakeEngine
    from submate.core.pipeline import JobManager
    JobManager.instance().engine_factory = lambda model_size: FakeEngine(
        model_size=model_size, delay=4.0)
    client.post("/api/batch", json={"paths": paths})
    time.sleep(0.3)
    resp = client.post("/api/batch/cancel", json={})
    assert resp.status_code == 200
    assert resp.get_json()["cancelled"] >= 1

    deadline = time.time() + 10
    while time.time() < deadline:
        items = client.get("/api/batch").get_json()["items"]
        if all(i["status"] in ("done", "failed", "cancelled") for i in items):
            break
        time.sleep(0.1)
    assert all(i["status"] in ("done", "failed", "cancelled") for i in items)


def test_project_name_dedup_in_db(env):
    db.create_project("talk", "/tmp/a.mp3", 10)
    db.create_project("talk", "/tmp/b.mp3", 10)
    second = db.create_project(db.unique_project_name("talk"), "/tmp/c.mp3", 10)
    names = {p["name"] for p in db.list_projects()}
    assert second["name"] == "talk (2)"
    assert names == {"talk", "talk (2)"}
