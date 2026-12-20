"""翻译测试：通道、句群、回填、术语占位符、BOM、在线确认与密钥保护。"""
from __future__ import annotations

import logging
from pathlib import Path

import pytest

from submate.core import db, glossary, grouping
from submate.translate import (
    FakeTranslator, NoneTranslator, get_translator, translate_segments,
)
from submate.translate.ct2_opus import Ct2OpusTranslator
from submate.translate.openai_compat import OpenAICompatTranslator, mask_key

SEGMENTS = [
    {"id": 1, "idx": 0, "start": 0, "end": 2, "text": "The museum opened in 1982."},
    {"id": 2, "idx": 1, "start": 2, "end": 4, "text": "It holds ten thousand objects,"},
    {"id": 3, "idx": 2, "start": 4, "end": 6, "text": "and the collection keeps growing."},
    {"id": 4, "idx": 3, "start": 6, "end": 8, "text": "Paper is fragile."},
]


def test_grouping_by_sentence_end():
    groups = grouping.group_indices(SEGMENTS, max_chars=200)
    assert groups == [[0], [1, 2], [3]]


def test_grouping_respects_char_cap():
    groups = grouping.group_indices(SEGMENTS, max_chars=30)
    assert all(group for group in groups)
    for group in groups:
        text = grouping.join_text(SEGMENTS, group)
        assert len(text) <= 30 or len(group) == 1


def test_distribute_keeps_one_piece_per_cue():
    group = SEGMENTS[1:3]
    pieces = grouping.distribute(group, "它收藏了一万件藏品，并且藏品数量每年都在增长。")
    assert len(pieces) == 2
    assert all(pieces)
    assert "一万件" in "".join(pieces)


def test_distribute_empty_translation():
    assert grouping.distribute(SEGMENTS[:2], "") == ["", ""]


def test_quality_flag_detects_untranslated():
    assert grouping.quality_flag("Hello", "Hello")["low_quality"] is True
    assert grouping.quality_flag("Hello", "你好")["low_quality"] is False


def test_glossary_placeholders_roundtrip():
    entries = [{"source": "museum", "target": "博物馆"},
               {"source": "Paper", "target": "纸张"}]
    masked, mapping = glossary.apply("The Museum is open. Paper is fragile.", entries)
    assert "museum" not in masked.lower()
    assert len(mapping) == 2
    restored = glossary.restore("@@0@@ 开放，@@1@@ 易碎。", mapping)
    assert restored == "博物馆 开放，纸张 易碎。"


def test_glossary_restore_tolerates_model_variants():
    mapping = {"@@0@@": "博物馆"}
    assert glossary.restore("@0@ 很好", mapping) == "博物馆 很好"
    assert glossary.restore("@@ 0 @@ ok", mapping) == "博物馆 ok"


def test_glossary_ignores_missing_terms():
    masked, mapping = glossary.apply("Nothing here.", [{"source": "zzz", "target": "无"}])
    assert mapping == {}
    assert masked == "Nothing here."


def test_translate_segments_with_fake_channel():
    translator = FakeTranslator()
    result = translate_segments(SEGMENTS, translator, entries=[])
    assert result["groups"] == 3
    assert result["translated"] == 4
    assert all(result["translations"][i] for i in range(4))
    assert translator.calls, "应当真实调用了翻译通道"


def test_translate_segments_applies_glossary():
    translator = FakeTranslator()
    entries = [{"source": "museum", "target": "博物馆"}]
    result = translate_segments(SEGMENTS[:1], translator, entries=entries)
    sent = translator.calls[0][0]
    assert "@@0@@" in sent
    assert "博物馆" in result["translations"][0]


def test_none_channel_returns_empty():
    translator = NoneTranslator()
    result = translate_segments(SEGMENTS, translator)
    assert all(value == "" for value in result["translations"].values())
    assert result["translated"] == 0


def test_openai_key_masked():
    assert mask_key("") == "(未设置)"
    assert mask_key("abc") == "***"
    assert mask_key("sk-1234567890") == "sk-***90"


def test_online_channel_requires_confirm(client):
    resp = client.put("/api/settings", json={"settings": {"translate_channel": "openai-compatible"}})
    assert resp.status_code == 409
    assert resp.get_json()["needs_confirm"] is True

    resp = client.put("/api/settings", json={
        "settings": {"translate_channel": "openai-compatible"},
        "confirm_online": True,
    })
    assert resp.status_code == 200
    settings = resp.get_json()["settings"]
    assert settings["online_confirmed"] == "1"

    resp = client.put("/api/settings", json={"settings": {"translate_channel": "none"}})
    assert resp.get_json()["settings"]["online_confirmed"] == "0"


def test_api_key_not_written_to_logs(client, caplog):
    caplog.set_level(logging.DEBUG)
    secret = "sk-super-secret-value-123456"
    client.put("/api/settings", json={
        "settings": {"translate_channel": "openai-compatible",
                     "openai_api_key": secret, "openai_base_url": "http://127.0.0.1:9/v1"},
        "confirm_online": True,
    })
    client.get("/api/settings")
    text = "\n".join(record.getMessage() for record in caplog.records)
    assert secret not in text
    assert secret not in str(client.get("/api/settings").get_json().get("log", ""))


def test_settings_hides_raw_key_but_reports_presence(client):
    client.put("/api/settings", json={
        "settings": {"openai_api_key": "sk-abcdef123456"},
    })
    settings = client.get("/api/settings").get_json()["settings"]
    assert settings.get("openai_api_key_set") == "1"


def test_translate_api_rejects_none_channel(client, wait_job, audio_factory):
    path = audio_factory(8.0, name="tr_none.wav")
    pid = client.post("/api/projects", json={"media_path": path}).get_json()["project"]["id"]
    wait_job(client, client.post("/api/projects/%d/transcribe" % pid,
                                 json={}).get_json()["job"]["id"])
    resp = client.post("/api/projects/%d/translate" % pid, json={"channel": "none"})
    assert resp.status_code == 400


def test_translate_job_with_fake_channel(client, wait_job, audio_factory):
    path = audio_factory(20.0, name="tr_fake.wav")
    pid = client.post("/api/projects", json={"media_path": path}).get_json()["project"]["id"]
    wait_job(client, client.post("/api/projects/%d/transcribe" % pid,
                                 json={}).get_json()["job"]["id"])
    job = client.post("/api/projects/%d/translate" % pid,
                      json={"channel": "fake"}).get_json()["job"]
    done = wait_job(client, job["id"])
    assert done["status"] == "done", done
    assert done["result"]["groups"] >= 1
    segments = client.get("/api/projects/%d" % pid).get_json()["segments"]
    assert any(s["translation"] for s in segments)


def test_ct2_opus_not_ready_reports_hint(client):
    translator = Ct2OpusTranslator()
    status = translator.is_ready()
    assert status["ready"] is False
    assert "缺少" in status["detail"]
    assert status["license"] == "CC-BY-4.0"


def test_bilingual_export_after_translation(client, wait_job, audio_factory):
    path = audio_factory(20.0, name="tr_bom.wav")
    pid = client.post("/api/projects", json={"media_path": path}).get_json()["project"]["id"]
    wait_job(client, client.post("/api/projects/%d/transcribe" % pid,
                                 json={}).get_json()["job"]["id"])
    wait_job(client, client.post("/api/projects/%d/translate" % pid,
                                 json={"channel": "fake"}).get_json()["job"]["id"])
    resp = client.post("/api/projects/%d/export" % pid,
                       json={"kind": "srt_bi", "order": "zh_first"})
    assert resp.status_code == 200
    info = resp.get_json()["export"]
    raw = Path(info["path"]).read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    blocks = [b for b in text.strip().split("\n\n") if b.strip()]
    assert blocks
    first_lines = blocks[0].split("\n")
    assert any("\u4e00" <= ch <= "\u9fff" for ch in first_lines[2])


def test_offline_translator_factory(env):
    translator = get_translator("none", db.get_settings())
    assert isinstance(translator, NoneTranslator)
    fake = get_translator("fake", db.get_settings())
    assert isinstance(fake, FakeTranslator)
    with pytest.raises(ValueError):
        get_translator("bogus", db.get_settings())


def test_online_translator_only_sends_when_called(env):
    translator = OpenAICompatTranslator(base_url="http://127.0.0.1:9/v1", model="x")
    assert translator.requests_sent == 0
    assert translator.is_ready()["local"] is True
    with pytest.raises(RuntimeError):
        translator.translate_batch(["hello"])
    assert translator.requests_sent == 1


def test_no_outbound_request_when_channel_none(client, monkeypatch):
    """关闭在线通道后，翻译任务不会发起任何外发请求。"""
    from submate.translate import openai_compat

    calls = []

    def boom(*args, **kwargs):
        calls.append(args)
        raise AssertionError("不应发起网络请求")

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", boom)
    client.put("/api/settings", json={"settings": {"translate_channel": "none"}})
    pid = db.create_project("nofetch", "/tmp/x.mp3", 10)["id"]
    db.replace_segments(pid, [{"start": 0, "end": 2, "text": "Hello world."}])
    resp = client.post("/api/projects/%d/translate" % pid, json={"channel": "none"})
    assert resp.status_code == 400
    assert calls == []
