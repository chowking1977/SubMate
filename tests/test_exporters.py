"""SRT / ASS 导出测试：格式、BOM、双语行序、ffmpeg 可解析。"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from submate.core import exporters
from submate.core.audio import ffmpeg_exe
from submate.core.text import ass_escape, ass_time, srt_time

SEGMENTS = [
    {"start": 0.0, "end": 2.5, "text": "The museum opened in 1982.", "translation": "博物馆于 1982 年开放。"},
    {"start": 2.6, "end": 6.204, "text": "It holds\nten thousand objects.", "translation": "它收藏了\n一万件藏品。"},
    {"start": 6.3, "end": 9.0, "text": "Paper is fragile.", "translation": ""},
]

PROJECT = {"id": 1, "name": "demo project", "duration": 9.0}


def test_time_formatting():
    assert srt_time(0) == "00:00:00,000"
    assert srt_time(3661.234) == "01:01:01,234"
    assert srt_time(-1) == "00:00:00,000"
    assert ass_time(0) == "0:00:00.00"
    assert ass_time(3661.234) == "1:01:01.23"


def test_srt_structure_and_crlf_free():
    content = exporters.build_srt(SEGMENTS)
    blocks = [b for b in content.strip().split("\n\n")]
    assert len(blocks) == 3
    assert blocks[0].split("\n")[0] == "1"
    assert blocks[0].split("\n")[1] == "00:00:00,000 --> 00:00:02,500"
    assert blocks[0].split("\n")[2] == "The museum opened in 1982."
    assert "它收藏了" not in content
    assert "\r" not in content


def test_srt_bilingual_en_first_and_zh_first():
    en_first = exporters.build_srt(SEGMENTS, bilingual=True, zh_first=False)
    zh_first = exporters.build_srt(SEGMENTS, bilingual=True, zh_first=True)
    first_block = en_first.split("\n\n")[0].split("\n")
    assert first_block[2] == "The museum opened in 1982."
    assert first_block[3] == "博物馆于 1982 年开放。"
    zh_block = zh_first.split("\n\n")[0].split("\n")
    assert zh_block[2] == "博物馆于 1982 年开放。"
    assert zh_block[3] == "The museum opened in 1982."


def test_bilingual_falls_back_to_english_without_translation():
    content = exporters.build_srt(SEGMENTS, bilingual=True)
    last = content.strip().split("\n\n")[-1].split("\n")
    assert last[2] == "Paper is fragile."
    assert len(last) == 3


def test_srt_file_has_utf8_bom(env):
    info = exporters.export(PROJECT, SEGMENTS, "srt_bi")
    raw = Path(info["path"]).read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert info["bom"] is True
    text = raw.decode("utf-8-sig")
    assert "博物馆" in text
    assert info["cues"] == 3


def test_ass_structure_bilingual_styles():
    content = exporters.build_ass(SEGMENTS, bilingual=True, title="demo")
    assert "[Script Info]" in content
    assert "Style: EN" in content and "Style: ZH" in content
    dialogues = [ln for ln in content.splitlines() if ln.startswith("Dialogue:")]
    assert len(dialogues) >= 5  # 前两条各 2 行（中/英），第三条只有英文
    assert ",ZH,,0,0,0,," in content
    assert "\\N" in content
    assert dialogue_time_format_ok(dialogues[0])


def dialogue_time_format_ok(line: str) -> bool:
    parts = line.split(",")
    return parts[1] in ("0:00:00.00",) and parts[2] == "0:00:02.50"


def test_ass_escape_braces():
    assert ass_escape("{tag} text") == "\\{tag\\} text"


def test_export_writes_files_and_parses_with_ffmpeg(env):
    """四种导出都要能被 ffmpeg 解析（真实调用 ffmpeg 转封装）。"""
    results = []
    for kind in ("srt_en", "srt_bi", "ass_en", "ass_bi"):
        info = exporters.export(PROJECT, SEGMENTS, kind)
        path = Path(info["path"])
        assert path.exists() and path.stat().st_size > 0
        out_fmt = "ass" if kind.startswith("srt") else "srt"
        proc = subprocess.run(
            [ffmpeg_exe(), "-hide_banner", "-v", "error", "-i", str(path),
             "-f", out_fmt, "pipe:1"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
        converted = proc.stdout.decode("utf-8", "replace")
        assert "00:00:02" in converted or "0:00:02" in converted, converted[:200]
        if kind.endswith("_bi"):
            assert "博物馆" in converted
        results.append(str(path))
    assert len(results) == 4


def test_export_filename_is_safe(env):
    project = {"id": 2, "name": "a/b:c*?d", "duration": 5}
    info = exporters.export(project, SEGMENTS, "srt_en")
    name = Path(info["path"]).name
    assert "/" not in Path(info["path"]).name
    assert ":" not in name and "*" not in name


def test_export_no_overwrite(env):
    first = exporters.export(PROJECT, SEGMENTS, "srt_en")
    second = exporters.export(PROJECT, SEGMENTS, "srt_en")
    assert first["path"] != second["path"]
    assert Path(second["path"]).exists()


def test_unknown_kind_rejected():
    with pytest.raises(ValueError):
        exporters.export(PROJECT, SEGMENTS, "vtt")
