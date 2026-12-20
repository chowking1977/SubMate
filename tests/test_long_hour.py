"""1 小时长音频压测：不崩、进度单调、导出可被 ffmpeg 解析。

默认跳过（生成 1 小时 wav 较慢），用 SUBMATE_SLOW=1 开启：
    SUBMATE_SLOW=1 pytest tests/test_long_hour.py -q -s
"""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

from submate.core.audio import ffmpeg_exe

pytestmark = pytest.mark.skipif(
    os.environ.get("SUBMATE_SLOW") != "1",
    reason="1 小时音频压测默认跳过，设置 SUBMATE_SLOW=1 开启",
)


def test_one_hour_audio_pipeline(client, audio_factory):
    path = audio_factory(3600.0, name="hour.wav")
    assert Path(path).stat().st_size > 100 * 1024 * 1024

    t0 = time.time()
    pid = client.post("/api/projects", json={"media_path": path}).get_json()["project"]["id"]
    job = client.post("/api/projects/%d/transcribe" % pid, json={}).get_json()["job"]

    samples = []
    deadline = time.time() + 1800
    while time.time() < deadline:
        record = client.get("/api/jobs/%d" % job["id"]).get_json()["job"]
        samples.append(record["progress"])
        if record["status"] in ("done", "failed", "cancelled"):
            break
        time.sleep(0.2)
    elapsed = time.time() - t0

    assert record["status"] == "done", record
    assert record["progress"] == 1.0
    assert samples == sorted(samples), "进度出现回退"
    assert len(samples) > 5

    detail = client.get("/api/projects/%d" % pid).get_json()
    segments = detail["segments"]
    assert len(segments) > 500
    prev_end = -1
    for seg in segments:
        assert seg["end"] > seg["start"]
        assert seg["start"] >= prev_end - 1e-6
        prev_end = seg["end"]

    export = client.post("/api/projects/%d/export" % pid, json={"kind": "srt_en"}).get_json()
    out = export["export"]["path"]
    proc = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-v", "error", "-i", out, "-f", "ass", "pipe:1"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    assert proc.returncode == 0
    print("1 小时音频：%d 条字幕，耗时 %.1fs，样本 %d 个，导出 %d 字节" % (
        len(segments), elapsed, len(samples), export["export"]["bytes"]))
