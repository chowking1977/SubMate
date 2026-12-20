"""离线翻译模型准备链路：不联网、不依赖真实 ctranslate2 / huggingface_hub。"""
from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest

from submate.translate import ct2_opus


@pytest.fixture()
def opus_env(tmp_path, monkeypatch):
    models = tmp_path / "models"
    monkeypatch.setenv("SUBMATE_MODELS", str(models))
    monkeypatch.setenv("SUBMATE_OPUS_DIR", str(models / "opus-mt-en-zh-ct2"))
    return models


def _make_src(models: Path, with_weights: bool = True) -> Path:
    src = models / "opus-mt-en-zh-src"
    src.mkdir(parents=True, exist_ok=True)
    (src / "config.json").write_bytes(b'{"arch":"marian"}')
    (src / "source.spm").write_bytes(b"src-spm")
    (src / "target.spm").write_bytes(b"tgt-spm")
    (src / "vocab.json").write_bytes(b"{}")
    if with_weights:
        (src / "pytorch_model.bin").write_bytes(b"weights")
    return src


def _fake_hf(monkeypatch, files):
    """伪造 huggingface_hub.snapshot_download，记录调用参数。"""
    calls = {}

    def snapshot_download(repo_id, local_dir, allow_patterns):
        calls["repo_id"] = repo_id
        calls["allow_patterns"] = list(allow_patterns)
        for name, data in files.items():
            path = Path(local_dir) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return local_dir

    module = types.ModuleType("huggingface_hub")
    module.snapshot_download = snapshot_download
    monkeypatch.setitem(sys.modules, "huggingface_hub", module)
    return calls


def _fake_converter(monkeypatch, seen, writes_spm: bool = False):
    """伪造 TransformersConverter：只写 CT2 产物，默认不写 spm。"""
    # 依赖探测按“已安装”处理（本用例注入的是假模块，find_spec 看不到）
    monkeypatch.setattr(ct2_opus, "_has_module", lambda name: True)

    class FakeConverter:
        def __init__(self, model_path, copy_files=None):
            seen["model_path"] = model_path
            seen["copy_files"] = copy_files

        def convert(self, output_dir, quantization=None, force=False):
            out = Path(output_dir)
            out.mkdir(parents=True, exist_ok=True)
            (out / "model.bin").write_bytes(b"ct2-weights")
            (out / "config.json").write_bytes(b'{"ct2":1}')
            (out / "shared_vocabulary.json").write_bytes(b"{}")
            if writes_spm:
                (out / "source.spm").write_bytes(b"src-spm")
                (out / "target.spm").write_bytes(b"tgt-spm")
            seen["quantization"] = quantization
            seen["force"] = force

    module = types.ModuleType("ctranslate2")
    module.converters = types.SimpleNamespace(TransformersConverter=FakeConverter)
    monkeypatch.setitem(sys.modules, "ctranslate2", module)


def test_write_manifest_creates_parent_dir(opus_env):
    target = opus_env / "opus-mt-en-zh-ct2"
    assert not target.exists()
    path = ct2_opus.write_manifest({"model.bin": "abc"})
    assert path == target / ct2_opus.MANIFEST_NAME
    assert json.loads(path.read_text(encoding="utf-8")) == {"model.bin": "abc"}


def test_download_requests_weights_and_writes_upstream_manifest(opus_env, monkeypatch):
    calls = _fake_hf(monkeypatch, {
        "config.json": b"{}", "source.spm": b"src", "target.spm": b"tgt",
        "vocab.json": b"{}", "pytorch_model.bin": b"weights",
    })
    result = ct2_opus.download(log=lambda *_: None)

    assert "*.bin" in calls["allow_patterns"]
    assert "*.safetensors" in calls["allow_patterns"]
    assert calls["repo_id"] == ct2_opus.HF_REPO

    manifest = Path(result["manifest"])
    assert manifest.name == ct2_opus.UPSTREAM_MANIFEST_NAME
    assert manifest.parent == Path(result["dir"])
    recorded = json.loads(manifest.read_text(encoding="utf-8"))
    assert "pytorch_model.bin" in recorded
    # 上游清单不能落在 CT2 目录（那里放产物清单）
    assert not (opus_env / "opus-mt-en-zh-ct2" / ct2_opus.MANIFEST_NAME).exists()


def test_download_rejects_result_without_weights(opus_env, monkeypatch):
    _fake_hf(monkeypatch, {"config.json": b"{}", "source.spm": b"src", "target.spm": b"tgt"})
    with pytest.raises(RuntimeError):
        ct2_opus.download(log=lambda *_: None)


def test_convert_passes_copy_files(opus_env, monkeypatch):
    _make_src(opus_env)
    seen = {}
    _fake_converter(monkeypatch, seen)
    ct2_opus.convert(log=lambda *_: None)

    assert seen["copy_files"] == ["source.spm", "target.spm"]
    assert seen["quantization"] == "int8"
    assert seen["force"] is True
    assert seen["model_path"] == str(opus_env / "opus-mt-en-zh-src")


def test_convert_output_is_ready_and_writes_ct2_manifest(opus_env, monkeypatch):
    _make_src(opus_env)
    seen = {}
    _fake_converter(monkeypatch, seen, writes_spm=False)   # 模拟旧版忽略 copy_files
    result = ct2_opus.convert(log=lambda *_: None)

    dest = Path(result["dir"])
    assert (dest / "source.spm").exists() and (dest / "target.spm").exists()
    ready = ct2_opus.Ct2OpusTranslator().is_ready()
    assert ready["ready"] is True, ready["detail"]

    recorded = json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))
    assert set(recorded) >= {"model.bin", "source.spm", "target.spm"}
    assert recorded["model.bin"] == ct2_opus.sha256_file(dest / "model.bin")


def test_verify_uses_ct2_manifest_not_upstream(opus_env):
    dest = opus_env / "opus-mt-en-zh-ct2"
    dest.mkdir(parents=True)
    for name, data in {"model.bin": b"ct2", "config.json": b'{"ct2":1}',
                       "shared_vocabulary.json": b"{}", "source.spm": b"s",
                       "target.spm": b"t"}.items():
        (dest / name).write_bytes(data)
    ct2_opus.write_manifest({n: ct2_opus.sha256_file(dest / n) for n in ct2_opus.CT2_FILES})

    # 上游清单里放一个错误的 config.json 哈希，不应影响产物校验
    src = _make_src(opus_env)
    ct2_opus.write_manifest({"config.json": "0" * 64},
                            src / ct2_opus.UPSTREAM_MANIFEST_NAME)

    report = ct2_opus.verify_files()
    assert report["ok"] is True, report
    assert report["mismatch"] == [] and report["missing"] == []


def test_verify_detects_tampered_artifact(opus_env):
    dest = opus_env / "opus-mt-en-zh-ct2"
    dest.mkdir(parents=True)
    for name in ct2_opus.CT2_FILES:
        (dest / name).write_bytes(b"ok")
    ct2_opus.write_manifest({n: ct2_opus.sha256_file(dest / n) for n in ct2_opus.CT2_FILES})

    (dest / "model.bin").write_bytes(b"tampered")
    (dest / "source.spm").unlink()

    report = ct2_opus.verify_files()
    assert report["ok"] is False
    assert [m["name"] for m in report["mismatch"]] == ["model.bin"]
    assert report["missing"] == ["source.spm"]
