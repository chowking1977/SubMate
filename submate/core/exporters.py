"""字幕导出：英文 SRT/ASS、双语 SRT/ASS（中英行序可切，SRT 带 UTF-8 BOM）。"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..config import VERSION, exports_dir
from . import text as textutil

BOM = "\ufeff"

SRT_KINDS = ("srt_en", "srt_bi")
ASS_KINDS = ("ass_en", "ass_bi")
KINDS = SRT_KINDS + ASS_KINDS

ASS_HEADER = """[Script Info]
; SubMate 生成
Title: {title}
ScriptType: v4.00+
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.601
PlayResX: 1920
PlayResY: 1080
Collisions: Normal

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{styles}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

STYLE_EN = (
    "Style: EN,Segoe UI,52,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,"
    "0,0,0,0,100,100,0,0,1,2.4,1.2,2,60,60,44,1"
)
STYLE_EN_ONLY = (
    "Style: EN,Segoe UI,56,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,"
    "0,0,0,0,100,100,0,0,1,2.4,1.2,2,60,60,52,1"
)
# 中文字体：默认 Windows 自带的微软雅黑；没有时可用环境变量
# SUBMATE_ASS_FONT_ZH="Noto Sans CJK SC" 指定 Linux 常见回退字体。
ASS_FONT_ZH = os.environ.get("SUBMATE_ASS_FONT_ZH", "Microsoft YaHei")
STYLE_ZH = (
    "Style: ZH,%s,48,&H00F2F2F2,&H000000FF,&H00000000,&H64000000,"
    "0,0,0,0,100,100,0,0,1,2.4,1.2,8,60,60,30,1" % ASS_FONT_ZH
)
# 中文为源语言时用这个样式（居下、字号略大）
STYLE_ZH_SRC = (
    "Style: ZH_SRC,%s,50,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,"
    "0,0,0,0,100,100,0,0,1,2.4,1.2,2,60,60,44,1" % ASS_FONT_ZH
)


def _clean_entries(segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for seg in segments:
        start = float(seg.get("start") or 0)
        end = float(seg.get("end") or 0)
        if end <= start:
            end = start + 0.2
        out.append({
            "start": start,
            "end": end,
            "text": (seg.get("text") or "").strip(),
            "translation": (seg.get("translation") or "").strip(),
        })
    return out


def build_srt(segments: List[Dict[str, Any]], bilingual: bool = False,
              zh_first: bool = False, source_lang: str = "en") -> str:
    """单语/双语 SRT。zh_first 表示“中文行在前”，与中文是源还是译文无关。"""
    blocks: List[str] = []
    index = 0
    zh_is_source = str(source_lang).lower() == "zh"
    for seg in _clean_entries(segments):
        source = textutil.srt_clean(seg["text"])
        target = textutil.srt_clean(seg["translation"])
        if not source and not target:
            continue
        if bilingual and target:
            if zh_first:
                first, second = (source, target) if zh_is_source else (target, source)
            else:
                first, second = (target, source) if zh_is_source else (source, target)
            body = "%s\n%s" % (first, second)
        else:
            body = source or target
        index += 1
        blocks.append("%d\n%s --> %s\n%s\n" % (
            index, textutil.srt_time(seg["start"]), textutil.srt_time(seg["end"]), body
        ))
    return "\n".join(blocks)


def _ass_events(segments: List[Dict[str, Any]], bilingual: bool,
                source_lang: str = "en") -> List[str]:
    events: List[str] = []
    zh_is_source = str(source_lang).lower() == "zh"
    src_style = "ZH_SRC" if zh_is_source else "EN"
    tgt_style = "EN" if zh_is_source else "ZH"
    for seg in _clean_entries(segments):
        source = textutil.ass_escape(seg["text"])
        target = textutil.ass_escape(seg["translation"])
        if not source and not target:
            continue
        start, end = textutil.ass_time(seg["start"]), textutil.ass_time(seg["end"])
        if bilingual and target:
            events.append("Dialogue: 0,%s,%s,%s,,0,0,0,,%s" % (start, end, src_style, source))
            events.append("Dialogue: 0,%s,%s,%s,,0,0,0,,%s" % (start, end, tgt_style, target))
        else:
            body = source or target
            events.append("Dialogue: 0,%s,%s,%s,,0,0,0,,%s" % (start, end, src_style, body))
    return events


def build_ass(segments: List[Dict[str, Any]], bilingual: bool = False,
              title: str = "SubMate", source_lang: str = "en") -> str:
    zh_is_source = str(source_lang).lower() == "zh"
    if bilingual:
        styles = "%s\n%s" % (STYLE_EN, STYLE_ZH_SRC if zh_is_source else STYLE_ZH)
    else:
        styles = STYLE_ZH_SRC if zh_is_source else STYLE_EN_ONLY
    header = ASS_HEADER.format(title=title.replace("\n", " "), styles=styles)
    return header + "\n".join(_ass_events(segments, bilingual, source_lang)) + "\n"


def export_filename(kind: str, base: str, source_lang: str = "en") -> str:
    suffix = {
        "srt_en": ".srt",
        "ass_en": ".ass",
        "srt_bi": ".bi.srt",
        "ass_bi": ".bi.ass",
    }[kind]
    if kind in ("srt_en", "ass_en"):
        suffix = (".zh" if str(source_lang).lower() == "zh" else ".en") + suffix
    return _safe_stem(base) + suffix


def _safe_stem(base: str) -> str:
    keep = []
    for ch in base:
        keep.append(ch if (ch.isalnum() or ch in "-_.()（）") else "_")
    stem = "".join(keep).strip("_") or "subtitle"
    return stem[:80]


def export(project: Dict[str, Any], segments: List[Dict[str, Any]], kind: str,
           zh_first: bool = False, out_dir: Optional[str] = None) -> Dict[str, Any]:
    """写导出文件，返回路径与内容校验信息。"""
    if kind not in KINDS:
        raise ValueError("未知导出类型：%s" % kind)
    source_lang = str(project.get("source_lang") or "en").lower()
    bilingual = kind.endswith("_bi")
    if kind.startswith("srt"):
        content = build_srt(segments, bilingual=bilingual, zh_first=zh_first,
                            source_lang=source_lang)
    else:
        content = build_ass(segments, bilingual=bilingual, source_lang=source_lang,
                            title=str(project.get("name") or "SubMate"))
    target_dir = Path(out_dir) if out_dir else exports_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / export_filename(kind, str(project.get("name") or "subtitle"),
                                        source_lang)
    i = 2
    while path.exists():
        path = target_dir / (Path(export_filename(kind, str(project.get("name")),
                                                 source_lang)).stem
                             + " (%d)" % i + Path(export_filename(kind, "", source_lang)).suffix)
        i += 1
    if kind.startswith("srt"):
        path.write_text(BOM + content, encoding="utf-8", newline="\n")
    else:
        path.write_text(content, encoding="utf-8", newline="\n")
    size = path.stat().st_size
    return {
        "path": str(path),
        "kind": kind,
        "bytes": size,
        "cues": content.count("Dialogue:") if kind.startswith("ass") else
                 len([b for b in content.split("\n\n") if b.strip()]),
        "bom": kind.startswith("srt"),
        "mtime": os.path.getmtime(str(path)),
        "exported_at": time.time(),
        "version": VERSION,
    }
