"""测试夹具：独立数据目录 + 假引擎 + 用 ffmpeg 生成真实音频。"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SUBMATE_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("SUBMATE_MODELS", str(tmp_path / "models"))
    monkeypatch.setenv("SUBMATE_EXPORTS", str(tmp_path / "data" / "exports"))
    monkeypatch.setenv("SUBMATE_ENGINE", "fake")
    monkeypatch.setenv("SUBMATE_NO_DIALOG", "1")
    from submate.core import db
    from submate.core.pipeline import JobManager

    db.reset_connection()
    JobManager._instance = None
    db.init_db()
    yield tmp_path
    JobManager._instance = None
    db.reset_connection()


@pytest.fixture()
def app(env):
    from submate.app import create_app
    from submate.core.pipeline import JobManager

    application = create_app(testing=True)
    JobManager.instance().start()
    yield application
    JobManager.instance().stop()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture(scope="session")
def audio_factory(tmp_path_factory):
    """用 ffmpeg lavfi 生成正弦波 wav（真实音频文件）。"""
    from submate.core.audio import ffmpeg_exe

    cache: dict = {}
    base = Path(os.environ.get("SUBMATE_TESTDATA") or tmp_path_factory.mktemp("audio"))

    def make(seconds: float = 6.0, name: str | None = None) -> str:
        key = (round(seconds, 3), name)
        if key in cache:
            return cache[key]
        target = base / (name or ("tone_%g.wav" % seconds))
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            subprocess.run(
                [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=%.3f" % seconds,
                 "-ac", "1", "-ar", "16000", str(target)],
                check=True,
            )
        cache[key] = str(target)
        return str(target)

    return make


@pytest.fixture()
def wait_job():
    import time

    def wait(client, job_id: int, timeout: float = 60.0):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            job = client.get("/api/jobs/%d" % job_id).get_json()["job"]
            last = job
            if job["status"] in ("done", "failed", "cancelled"):
                return job
            time.sleep(0.05)
        raise AssertionError("任务超时未结束：%r" % (last,))

    return wait
