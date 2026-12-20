"""离线翻译准备链路：未就绪提示、缺依赖拦阻、失败原因、成功后状态刷新。

原则：所有网络与转换都用 mock，不伪造真实下载结果。
"""
from __future__ import annotations

import sys
import types

import pytest

from submate.core import db
from submate.translate import ct2_opus


def _project_with_segments() -> int:
    pid = db.create_project("demo", "/tmp/demo.wav", 4.0)["id"]
    db.replace_segments(pid, [
        {"idx": 0, "start": 0.0, "end": 2.0, "text": "Hello world."},
        {"idx": 1, "start": 2.0, "end": 4.0, "text": "Goodbye."},
    ])
    return pid


def test_setup_status_lists_missing_files_and_deps(client, monkeypatch):
    monkeypatch.setattr(ct2_opus, "_has_module", lambda name: False)
    setup = client.get("/api/translate/setup").get_json()["setup"]

    assert setup["ready"] is False
    assert setup["missing_files"] == list(ct2_opus.RUNTIME_FILES)
    assert set(setup["missing_deps"]) == {
        "huggingface_hub", "ctranslate2", "sentencepiece", "transformers", "torch"}
    assert setup["can_prepare"] is False
    assert "requirements-extra" in setup["install_hint"]
    assert "拷" in setup["manual_hint"]


def test_not_ready_detail_points_to_setup_entry(client):
    status = ct2_opus.Ct2OpusTranslator().is_ready()
    assert status["ready"] is False
    assert "缺少" in status["detail"]
    assert "准备离线模型" in status["detail"]


def test_setup_rejected_when_deps_missing(client, monkeypatch):
    monkeypatch.setattr(ct2_opus, "_has_module", lambda name: name == "huggingface_hub")
    before = len(db.list_jobs(limit=200))
    resp = client.post("/api/translate/setup", json={"step": "all"})
    body = resp.get_json()

    assert resp.status_code == 409
    assert body["needs_deps"] is True
    assert "torch" in body["missing_deps"]
    assert "requirements-extra" in body["error"]
    assert len(db.list_jobs(limit=200)) == before   # 依赖不齐时不该产生垃圾任务


def test_translate_returns_needs_setup_not_failed_job(client):
    pid = _project_with_segments()
    db.set_settings({"translate_channel": "ct2-opus"})
    before = len(db.list_jobs(limit=200))
    resp = client.post("/api/projects/%d/translate" % pid, json={"channel": "ct2-opus"})
    body = resp.get_json()

    assert resp.status_code == 409
    assert body["needs_setup"] is True
    assert body["setup"]["missing_files"]
    assert "设置页" in body["error"]
    assert len(db.list_jobs(limit=200)) == before


def test_setup_job_success_marks_channel_ready(client, wait_job, monkeypatch):
    """假下载 + 假转换写产物，跑完整 job，验证状态刷新为就绪。"""
    monkeypatch.setattr(ct2_opus, "_has_module", lambda name: True)
    seen = []

    def fake_download(dest=None, log=print, direction=None):
        seen.append("download")
        return {"dir": "fake-src"}

    def fake_convert(src_dir=None, dest=None, log=print, direction=None):
        seen.append("convert")
        root = ct2_opus.model_root(direction)
        root.mkdir(parents=True, exist_ok=True)
        for name in ct2_opus.CT2_FILES:
            (root / name).write_bytes(b"fake-" + name.encode())
        ct2_opus.write_manifest(
            {n: ct2_opus.sha256_file(root / n) for n in ct2_opus.CT2_FILES},
            root / ct2_opus.model_info(direction or "en-zh")["manifest"])
        return {"dir": str(root)}

    monkeypatch.setattr(ct2_opus, "download", fake_download)
    monkeypatch.setattr(ct2_opus, "convert", fake_convert)

    resp = client.post("/api/translate/setup", json={"step": "all"})
    assert resp.status_code == 202
    job = wait_job(client, resp.get_json()["job"]["id"])
    assert job["status"] == "done", job.get("error")
    assert seen == ["download", "convert"]

    setup = client.get("/api/translate/setup").get_json()["setup"]
    assert setup["ready"] is True
    assert setup["missing_files"] == []

    channels = client.get("/api/channels").get_json()["channels"]
    opus = [c for c in channels if c["channel"] == "ct2-opus"][0]
    assert opus["ready"] is True


def test_setup_job_failure_keeps_reason(client, wait_job, monkeypatch):
    monkeypatch.setattr(ct2_opus, "_has_module", lambda name: True)

    def boom(dest=None, log=print, direction=None):
        raise RuntimeError("下载失败（网络/代理/磁盘）：TLS connect error")

    monkeypatch.setattr(ct2_opus, "download", boom)
    resp = client.post("/api/translate/setup", json={"step": "download"})
    job = wait_job(client, resp.get_json()["job"]["id"])

    assert job["status"] == "failed"
    assert "TLS connect error" in (job["error"] or "")


def test_download_wraps_network_error(env, monkeypatch):
    module = types.ModuleType("huggingface_hub")

    def snapshot_download(**kwargs):
        raise OSError("TLS connect error: unexpected eof while reading")

    module.snapshot_download = snapshot_download
    monkeypatch.setitem(sys.modules, "huggingface_hub", module)

    with pytest.raises(RuntimeError) as excinfo:
        ct2_opus.download(log=lambda *_: None)
    message = str(excinfo.value)
    assert "下载失败" in message
    assert "TLS connect error" in message
    assert "离线拷贝" in message


def test_convert_wraps_converter_error(env, monkeypatch):
    monkeypatch.setattr(ct2_opus, "_has_module", lambda name: True)
    src = ct2_opus.models_dir() / "opus-mt-en-zh-src"
    src.mkdir(parents=True, exist_ok=True)
    (src / "config.json").write_bytes(b"{}")
    (src / "pytorch_model.bin").write_bytes(b"weights")
    (src / "source.spm").write_bytes(b"s")
    (src / "target.spm").write_bytes(b"t")

    class FailingConverter:
        def __init__(self, path, copy_files=None):
            pass

        def convert(self, output_dir, quantization=None, force=False):
            raise RuntimeError("No module named 'torch'")

    fake = types.ModuleType("ctranslate2")
    fake.converters = types.SimpleNamespace(TransformersConverter=FailingConverter)
    monkeypatch.setitem(sys.modules, "ctranslate2", fake)

    with pytest.raises(RuntimeError) as excinfo:
        ct2_opus.convert(log=lambda *_: None)
    message = str(excinfo.value)
    assert "转换失败" in message
    assert "No module named 'torch'" in message
    assert "拷过来" in message
