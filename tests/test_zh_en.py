"""中文链路与 i18n：CJK 断句、方向路由、中文句群、双语导出、文案键齐全。"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from submate.config import LANG_PRESETS
from submate.core import exporters, grouping, textseg
from submate.core.asr import resolve_model
from submate.core.audio import ffmpeg_exe
from submate.translate import direction_for, target_lang_for
from submate.translate.ct2_opus import Ct2OpusTranslator, model_root

REPO = Path(__file__).resolve().parent.parent
STATIC = REPO / "submate" / "static" / "js"


def _cjk_words(text: str, per_char: float = 0.22, start: float = 0.0):
    """把中文串拆成单字词时间戳，标点并入前一个字。"""
    words = []
    t = start
    for ch in text:
        words.append({"word": ch, "start": round(t, 3), "end": round(t + per_char * 0.9, 3)})
        t += per_char
    return words


CJK_SAMPLE = (
    "博物馆于一九八二年对外开放。馆内收藏了来自世界各地的一万多件器物，"
    "藏品数量每年都在增长。观众常问灯光为什么这么暗。"
)


def test_cjk_segmentation_width_lines_and_cps():
    cues = textseg.segment_words_cjk(_cjk_words(CJK_SAMPLE))
    assert cues, "中文断句不应为空"
    for cue in cues:
        lines = cue["text"].split("\n")
        assert len(lines) <= 2
        for line in lines:
            assert textseg.cjk_char_count(line) <= textseg.CJK_MAX_CHARS
        duration = cue["end"] - cue["start"]
        assert textseg.cjk_cps(cue["text"].replace("\n", ""), duration) <= textseg.CJK_MAX_CPS * 1.2
    # 时间轴单调不重叠
    for prev, cur in zip(cues, cues[1:]):
        assert cur["start"] >= prev["end"] - 1e-6


def test_cjk_split_on_punctuation_and_pause():
    text = "今天天气很好，我们去公园散步。明天可能下雨。"
    words = _cjk_words(text)
    cues = textseg.segment_words_cjk(words)
    joined = "".join(c["text"].replace("\n", "") for c in cues)
    assert joined.replace("，", "").replace("。", "") == text.replace("，", "").replace("。", "")
    # 长停顿也要能切开
    words = _cjk_words("第一段内容比较短")
    words += [{"word": ch, "start": round(5.0 + i * 0.2, 3), "end": round(5.1 + i * 0.2, 3)}
              for i, ch in enumerate("第二段内容也比较短")]
    cues = textseg.segment_words_cjk(words, pause_threshold=0.4)
    assert len(cues) >= 2


def test_cjk_preset_constants():
    preset = LANG_PRESETS["zh"]
    assert preset["asr_model"] == "small"
    assert preset["max_chars_per_line"] == textseg.CJK_MAX_CHARS == 18
    assert abs(preset["max_cps"] - textseg.CJK_MAX_CPS) < 1e-9
    assert abs(preset["pause_threshold"] - textseg.CJK_PAUSE) < 1e-9


def test_resolve_model_for_source_lang():
    assert resolve_model("zh", "base.en") == "small"
    assert resolve_model("zh", "") == "small"
    assert resolve_model("en", "base.en") == "base.en"
    assert resolve_model("en", "small") == "small"


def test_direction_routing():
    assert direction_for("en") == "en-zh"
    assert direction_for("zh") == "zh-en"
    assert target_lang_for("zh") == "en"
    assert target_lang_for("en") == "zh"
    assert model_root("en-zh").name == "opus-mt-en-zh-ct2"
    assert model_root("zh-en").name == "opus-mt-zh-en-ct2"
    assert Ct2OpusTranslator(direction="zh-en").direction == "zh-en"


def test_zh_grouping_uses_cjk_metrics():
    segments = [
        {"text": "博物馆于一九八二年对外开放。"},
        {"text": "馆内收藏了一万多件器物，藏品每年增长。"},
        {"text": "观众常问灯光为什么这么暗。"},
    ]
    groups = grouping.group_indices(segments, max_chars=90, cjk=True)
    assert groups == [[0], [1], [2]]
    assert grouping.join_text(segments, [0, 1], cjk=True) == (
        "博物馆于一九八二年对外开放。馆内收藏了一万多件器物，藏品每年增长。")
    # 英文目标切分：每段都应含有拉丁字母
    pieces = grouping.distribute(segments, "The museum opened in 1982. It holds many objects.",
                                 target_lang="en")
    assert len(pieces) == 3
    assert all(piece and re.search(r"[A-Za-z]", piece) for piece in pieces)
    flag = grouping.quality_flag(segments[0]["text"], pieces[0], target_lang="en")
    assert flag["low_quality"] is False


def test_bilingual_srt_zh_source_order_and_bom(env):
    segments = [
        {"start": 0.0, "end": 2.0, "text": "博物馆于 1982 年开放。", "translation": "The museum opened in 1982."},
        {"start": 2.2, "end": 4.0, "text": "纸张很脆弱。", "translation": "Paper is fragile."},
    ]
    zh_first = exporters.build_srt(segments, bilingual=True, zh_first=True, source_lang="zh")
    block = zh_first.split("\n\n")[0].split("\n")
    assert block[2] == "博物馆于 1982 年开放。"
    assert block[3] == "The museum opened in 1982."

    en_first = exporters.build_srt(segments, bilingual=True, zh_first=False, source_lang="zh")
    block = en_first.split("\n\n")[0].split("\n")
    assert block[2] == "The museum opened in 1982."

    info = exporters.export({"name": "zh demo", "source_lang": "zh"}, segments, "srt_bi")
    raw = Path(info["path"]).read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert Path(info["path"]).name.endswith(".bi.srt")


def test_bilingual_ass_zh_source_font_fallback(env):
    segments = [{"start": 0.0, "end": 2.0, "text": "博物馆开放。", "translation": "The museum is open."}]
    content = exporters.build_ass(segments, bilingual=True, title="zh", source_lang="zh")
    assert "Style: ZH_SRC" in content
    assert "Microsoft YaHei" in content
    dialogues = [ln for ln in content.splitlines() if ln.startswith("Dialogue:")]
    assert len(dialogues) == 2
    assert dialogues[0].split(",")[3] == "ZH_SRC"    # 中文源在上
    assert dialogues[1].split(",")[3] == "EN"

    meeting = Path(str(env / "zh.ass"))
    meeting.write_text(content, encoding="utf-8")
    proc = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-v", "error", "-i", str(meeting), "-f", "srt", "pipe:1"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    assert "博物馆" in proc.stdout.decode("utf-8", "replace")


def _load_dict(name: str) -> dict:
    text = (STATIC / "lang" / name).read_text(encoding="utf-8")
    m = re.search(r"window\.SUBMATE_LANG_\w+ = (\{.*\});", text, re.S)
    assert m, "字典文件格式不对：%s" % name
    return json.loads(m.group(1))


def test_i18n_dicts_have_same_keys():
    zh = _load_dict("zh.js")
    en = _load_dict("en.js")
    assert zh.keys() == en.keys()
    assert len(zh) > 120


def test_i18n_covers_html_and_js_keys():
    zh = _load_dict("zh.js")
    html = (REPO / "submate" / "templates" / "index.html").read_text(encoding="utf-8")
    used = set(re.findall(r'data-i18n(?:-placeholder|-title)?="([^"]+)"', html))
    assert used, "HTML 里没有 data-i18n"
    missing = sorted(k for k in used if k not in zh)
    assert not missing, "HTML 缺少文案键：%s" % missing

    app = (STATIC / "app.js").read_text(encoding="utf-8")
    keys = set(re.findall(r"T\('([^']+)'\)", app))
    assert keys, "app.js 没有使用 T()"
    missing_js = sorted(k for k in keys if k not in zh)
    assert not missing_js, "app.js 缺少文案键：%s" % missing_js


def test_zh_missing_model_message(client, wait_job, audio_factory, monkeypatch):
    from submate.core import pipeline

    monkeypatch.setenv("SUBMATE_ENGINE", "")
    path = audio_factory(1.0, name="zh_missing.wav")
    project = pipeline.create_project_from_path(path, source_lang="zh")
    assert project["source_lang"] == "zh"
    job = pipeline.JobManager.instance().submit(
        "transcribe", project["id"], {"source_lang": "zh"})
    done = wait_job(client, job["id"])

    assert done["status"] == "failed"
    error = done.get("error") or ""
    assert "中文转写模型" in error
    assert "models/small" in error.replace("\\", "/")
    assert "多语言" in error


def test_translate_job_routes_zh_source_to_en(client, wait_job):
    from submate.core import db, pipeline

    pid = db.create_project("zh demo", "/tmp/zh.wav", 4.0, source_lang="zh")["id"]
    db.replace_segments(pid, [
        {"idx": 0, "start": 0.0, "end": 2.0, "text": "博物馆开放。"},
        {"idx": 1, "start": 2.0, "end": 4.0, "text": "纸张脆弱。"},
    ])
    job = pipeline.JobManager.instance().submit("translate", pid, {"channel": "fake"})
    done = wait_job(client, job["id"])

    assert done["status"] == "done", done.get("error")
    assert done["result"]["direction"] == "zh-en"
    assert done["result"]["target_lang"] == "en"
