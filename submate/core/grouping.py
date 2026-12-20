"""句群翻译：合并成句群送翻，再按中文占比/长度回填到各条字幕。"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Sequence

from .text import cjk_ratio, normalize_space

SENTENCE_END = ".!?…。！？"
ZH_BREAK = "，。；：、！？…,.!?;:"

GROUP_MAX_CHARS = 90


def group_indices(segments: Sequence[Dict[str, Any]],
                  max_chars: int = GROUP_MAX_CHARS,
                  cjk: bool = False) -> List[List[int]]:
    """按句末标点或累计 ≤max_chars 组成句群，返回索引分组。

    cjk=True 时按中文字符数计算长度（不数空格），句末标点仍用中英共用集合。
    """
    groups: List[List[int]] = []
    current: List[int] = []
    acc = 0
    for i, seg in enumerate(segments):
        text = normalize_space((seg.get("text") or "").replace("\n", ""))
        if not text:
            if current:
                groups.append(current)
                current, acc = [], 0
            continue
        length = max(1, len(re.sub(r"\s+", "", text)) if cjk else len(text))
        if current and acc + length > max_chars:
            groups.append(current)
            current, acc = [], 0
        current.append(i)
        acc += length + 1
        if text.rstrip("\"'”’)").endswith(tuple(SENTENCE_END)):
            groups.append(current)
            current, acc = [], 0
    if current:
        groups.append(current)
    return groups


def join_text(segments: Sequence[Dict[str, Any]], indices: Sequence[int],
              cjk: bool = False) -> str:
    if cjk:
        return normalize_space("".join(
            (segments[i].get("text") or "").replace("\n", "").strip() for i in indices))
    return normalize_space(" ".join(
        normalize_space((segments[i].get("text") or "").replace("\n", " ")) for i in indices
    ))


def _split_zh(text: str, weights: List[float]) -> List[str]:
    """按权重把中文译文切成若干段，优先在中文标点处断开。"""
    text = normalize_space(text)
    n = len(weights)
    if n <= 1:
        return [text]
    total = sum(weights) or float(n)
    pieces: List[str] = []
    pos = 0
    remaining_total = total
    for i in range(n - 1):
        weight = weights[i]
        share = weight / remaining_total if remaining_total else 1.0 / (n - i)
        target = pos + max(1, int(round(len(text) - pos) * share))
        if target >= len(text):
            pieces.append(text[pos:])
            pos = len(text)
            remaining_total -= weight
            continue
        window = 6
        low = max(pos + 1, target - window)
        high = min(len(text), target + window)
        best = target
        for probe in range(low, high):
            if text[probe] in ZH_BREAK:
                best = probe + 1
                break
        pieces.append(text[pos:best])
        pos = best
        remaining_total -= weight
    pieces.append(text[pos:])
    return [normalize_space(p) for p in pieces]


def _split_en(text: str, weights: List[float]) -> List[str]:
    """按权重把英文译文切成若干段，优先在空格处断开。"""
    text = normalize_space(text)
    n = len(weights)
    if n <= 1:
        return [text]
    total = sum(weights) or float(n)
    pieces: List[str] = []
    pos = 0
    remaining = total
    for i in range(n - 1):
        weight = weights[i]
        share = weight / remaining if remaining else 1.0 / (n - i)
        target = pos + max(1, int(round((len(text) - pos) * share)))
        best = min(max(pos + 1, target), len(text))
        for probe in range(min(len(text) - 1, target + 8), max(pos, target - 8), -1):
            if text[probe] == " ":
                best = probe
                break
        if best <= pos:
            best = min(len(text), pos + 1)
        pieces.append(text[pos:best].strip())
        pos = best
        remaining -= weight
    pieces.append(text[pos:].strip())
    return [normalize_space(p) for p in pieces]


def latin_ratio(text: str) -> float:
    stripped = normalize_space(text)
    if not stripped:
        return 0.0
    letters = sum(1 for ch in stripped if ch.isascii() and ch.isalpha())
    return letters / len(stripped)


def distribute(group: Sequence[Dict[str, Any]], translation: str,
               target_lang: str = "zh") -> List[str]:
    """把句群译文按源文本长度权重切回每条字幕，并做非空兜底。"""
    translation = normalize_space(translation)
    if not translation:
        return [""] * len(group)
    weights = [max(2.0, len(re.sub(r"\s+", "", seg.get("text") or "")))
               for seg in group]
    if str(target_lang).lower() == "en":
        pieces = _split_en(translation, weights)
    else:
        pieces = _split_zh(translation, weights)
    out: List[str] = []
    for i in range(len(group)):
        piece = pieces[i] if i < len(pieces) else ""
        out.append(piece)
    # 空片段向前借一段，避免出现有音无字
    for i in range(len(out)):
        if not out[i]:
            donor = next((j for j in range(len(out)) if len(out[j]) > 1), None)
            if donor is not None and len(out[donor]) >= 2:
                out[i] = out[donor][:1]
                out[donor] = out[donor][1:] or out[donor]
    return out


def quality_flag(source: str, translation: str,
                 target_lang: str = "zh") -> Dict[str, Any]:
    """回填质量标记：目标语言占比过低说明可能没翻或回填错位。"""
    if str(target_lang).lower() == "en":
        ratio = latin_ratio(translation)
        threshold = 0.4
    else:
        ratio = cjk_ratio(translation)
        threshold = 0.2
    return {
        "cjk_ratio": round(cjk_ratio(translation), 3),
        "latin_ratio": round(latin_ratio(translation), 3),
        "target_ratio": round(ratio, 3),
        "low_quality": bool(translation) and ratio < threshold,
        "empty": not translation,
        "source_chars": len(source),
    }
