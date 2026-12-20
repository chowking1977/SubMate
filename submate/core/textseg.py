"""自研断句：句末标点优先 → 停顿切分 → 行宽/CPS 约束 → 时间轴整理。

单位约定：
- 字符数按 "去掉首尾空白后的全部字符（含词间空格）" 统计；
- 单条字幕最多 2 行 × 42 字符；
- CPS = 字符数 / 显示时长（秒），默认上限 20；
- 禁止在虚词（功能词）前断行/断句，避免 "the / cat" 这类切分。
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence

from . import text as textutil

SENTENCE_END = ".!?…。！？"
CLAUSE_PUNCT = ";:,—–、，；："
CONJUNCTIONS = {
    "and", "but", "or", "so", "because", "although", "though", "while", "whereas",
    "which", "who", "whom", "whose", "that", "if", "when", "whenever", "unless",
    "until", "since", "after", "before", "then", "yet", "nor", "however",
    "therefore", "meanwhile", "instead", "otherwise", "plus",
}

# 虚词：断行位置之后不应以这些词开头。
# hard = 冠词/介词/助动词/代词等，断行后出现明显割裂；soft = 从句引导词等，尚可接受。
HARD_FUNCTION_WORDS = {
    "a", "an", "the", "of", "to", "in", "on", "at", "by", "with", "from",
    "into", "onto", "over", "under", "about", "as", "than", "and", "or", "nor",
    "but", "is", "are", "was", "were", "be", "been", "being", "am", "do",
    "does", "did", "has", "have", "had", "will", "would", "can", "could",
    "shall", "should", "may", "might", "must", "not", "no", "its", "his",
    "her", "their", "our", "my", "your", "him", "them", "us", "this",
    "these", "those", "there", "here",
}
SOFT_FUNCTION_WORDS = {
    "because", "if", "when", "while", "which", "who", "whom", "whose", "that",
    "why", "how", "what", "where", "whether", "although", "though", "since",
    "after", "before", "until", "unless", "so", "yet", "then", "also", "just",
    "only", "very", "all", "some", "any", "more", "most", "such", "both",
    "each", "up", "out", "off", "too", "well", "he", "she", "they", "we",
    "you", "i",
}
FUNCTION_WORDS = HARD_FUNCTION_WORDS | SOFT_FUNCTION_WORDS


def word_dicts(words: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """规整词时间戳：去空词、排序、修正倒挂。"""
    out: List[Dict[str, Any]] = []
    for w in words:
        token = str(w.get("word", "") or "").strip()
        if not token:
            continue
        try:
            start = float(w.get("start") or 0.0)
            end = float(w.get("end") or 0.0)
        except (TypeError, ValueError):
            continue
        if end < start:
            end = start
        if out and start < out[-1]["start"]:
            start = out[-1]["start"]
        if end < start:
            end = start
        out.append({"word": token, "start": start, "end": end})
    return out


def _ends_sentence(token: str) -> bool:
    stripped = token.rstrip("\"')]”’")
    return bool(stripped) and stripped[-1] in SENTENCE_END


def _ends_clause(token: str) -> bool:
    stripped = token.rstrip("\"')]”’")
    return bool(stripped) and stripped[-1] in CLAUSE_PUNCT


def _first_alpha(token: str) -> str:
    m = re.search(r"[A-Za-z']+", token)
    return m.group(0).lower() if m else ""


def function_level(token: str) -> int:
    """0=实词，1=软虚词（从句引导/代词），2=硬虚词（冠词/介词/助动词）。"""
    head = _first_alpha(token)
    if not head:
        return 0
    if head in HARD_FUNCTION_WORDS:
        return 2
    if head in SOFT_FUNCTION_WORDS:
        return 1
    return 0


def is_function_word(token: str) -> bool:
    return function_level(token) > 0


def head_penalty(token: str) -> float:
    level = function_level(token)
    return -5.0 if level == 2 else (-0.6 if level == 1 else 0.0)


def tail_penalty(token: str) -> float:
    """行/条末尾悬空虚词（" ...dark and"）需要惩罚。"""
    if _ends_sentence(token) or _ends_clause(token):
        return 0.0
    level = function_level(token)
    return -3.0 if level == 2 else (-1.0 if level == 1 else 0.0)


def char_count(text: str) -> int:
    return len(text.strip())


def cps(text: str, duration: float) -> float:
    if duration <= 0:
        return float("inf")
    return char_count(text) / duration


def join_words(words: Sequence[Dict[str, Any]]) -> str:
    parts: List[str] = []
    for w in words:
        token = w["word"].strip()
        if not parts:
            parts.append(token)
            continue
        prev = parts[-1]
        if token[:1] in ",.!?;:…%)]}”’" or prev.endswith(("(", "“", "'", "-", "/")):
            parts[-1] = prev + token
        else:
            parts.append(token)
    return " ".join(parts).strip()


def build_units(words: Sequence[Dict[str, Any]], pause_threshold: float = 0.45
                ) -> List[List[Dict[str, Any]]]:
    """按句末标点或超阈值停顿切成句子单元。"""
    units: List[List[Dict[str, Any]]] = []
    current: List[Dict[str, Any]] = []
    for i, w in enumerate(words):
        current.append(w)
        next_word = words[i + 1] if i + 1 < len(words) else None
        pause = (next_word["start"] - w["end"]) if next_word else 0.0
        if _ends_sentence(w["word"]) or next_word is None or pause > pause_threshold:
            if current:
                units.append(current)
                current = []
    if current:
        units.append(current)
    return units


def cue_head_penalty(token: str) -> float:
    """条级断句对虚词开头的容忍度高于折行（字幕以 and/but 开头可接受）。"""
    level = function_level(token)
    return -1.5 if level == 2 else (-0.3 if level == 1 else 0.0)


def _split_score(words: Sequence[Dict[str, Any]], i: int, max_chars: int,
                 max_cps: float) -> Optional[float]:
    """给 "在第 i 个词后断" 打分，None 表示不可选。"""
    left, right = words[:i + 1], words[i + 1:]
    if not left or not right:
        return None
    left_text = join_words(left)
    left_len = char_count(left_text)
    if left_len > max_chars:
        return None
    gap = right[0]["start"] - left[-1]["end"]
    duration = max(0.01, left[-1]["end"] - left[0]["start"])
    score = 0.0
    if _ends_sentence(left[-1]["word"]):
        score += 6.0
    if _ends_clause(left[-1]["word"]):
        score += 3.0
    if gap >= 0.25:
        score += 2.0
    head = _first_alpha(right[0]["word"])
    if head in CONJUNCTIONS:
        score += 1.5
    score += cue_head_penalty(right[0]["word"])  # 尽量避免在虚词前断
    score += tail_penalty(left[-1]["word"])      # 避免行尾悬空虚词
    score -= abs(left_len - max_chars * 0.55) / max_chars * 2.0
    left_cps = cps(left_text, duration)
    if left_cps > max_cps:
        score -= (left_cps - max_cps) / max_cps * 3.0
    return score
    left_cps = cps(left_text, duration)
    if left_cps > max_cps:
        score -= (left_cps - max_cps) / max_cps * 3.0
    return score


def _wrappable(text: str, max_chars: int, max_lines: int = 2) -> bool:
    """判断一段文本能否在 max_lines 行、每行 max_chars 内摆下（不丢字）。"""
    lines = wrap_lines(text, max_chars, max_lines)
    return len(lines) > 1 and all(char_count(line) <= max_chars for line in lines)


def split_cue_words(words: Sequence[Dict[str, Any]], max_chars: int,
                    max_lines: int, max_cps: float) -> List[List[Dict[str, Any]]]:
    """把过长单元递归切成若干条 "≤max_lines 行 × ≤max_chars" 的字幕词组。"""
    budget = max_chars * max_lines
    text = join_words(words)
    if char_count(text) <= max_chars or len(words) < 2:
        return [list(words)]
    if char_count(text) <= budget and _wrappable(text, max_chars, max_lines):
        return [list(words)]
    best_i, best_score = None, None
    for i in range(len(words) - 1):
        score = _split_score(words, i, budget, max_cps)
        if score is not None and (best_score is None or score > best_score):
            best_i, best_score = i, score
    if best_i is None:
        # 没有合规位置（例如单个超长词）：按能容纳的最长前缀硬切
        acc: List[Dict[str, Any]] = []
        for w in words:
            if acc and char_count(join_words(acc + [w])) > budget:
                break
            acc.append(w)
        best_i = max(0, len(acc) - 1)
    return split_cue_words(words[:best_i + 1], max_chars, max_lines, max_cps) + \
        split_cue_words(words[best_i + 1:], max_chars, max_lines, max_cps)


def wrap_lines(text: str, max_chars: int = 42, max_lines: int = 2) -> List[str]:
    """把一条字幕文本折成 ≤max_lines 行、每行 ≤max_chars。

    两行都装不下时返回单行超宽文本（不截断、不丢字），由校验提示人工处理；
    调用方（断句管线）已经保证单条 ≤ max_chars*max_lines，正常不会走到该分支。
    """
    text = " ".join(text.split())
    if char_count(text) <= max_chars or max_lines <= 1:
        return [text]
    tokens = text.split(" ")
    best: Optional[int] = None
    best_score = None
    for i in range(1, len(tokens)):
        first = " ".join(tokens[:i])
        second = " ".join(tokens[i:])
        # 硬约束：两行都不能超宽，否则宁可保留整行
        if char_count(first) > max_chars or char_count(second) > max_chars:
            continue
        score = 0.0
        if first.endswith(tuple(CLAUSE_PUNCT + SENTENCE_END)):
            score += 3.0
        score += head_penalty(tokens[i])
        score += tail_penalty(tokens[i - 1])
        # 两行均衡优先于其他次要项
        score -= abs(char_count(first) - char_count(second)) / max_chars * 4.0
        if best_score is None or score > best_score:
            best, best_score = i, score
    if best is None:
        return [text]
    return [" ".join(tokens[:best]), " ".join(tokens[best:])]


def merge_fragments(cues: List[List[Dict[str, Any]]], max_chars: int,
                    max_cps: float, pause_threshold: float) -> List[List[Dict[str, Any]]]:
    """合并过短碎片（<3 词 或 <0.9s），避免闪屏。"""
    if not cues:
        return cues
    merged: List[List[Dict[str, Any]]] = []
    for cue in cues:
        if not merged:
            merged.append(list(cue))
            continue
        prev = merged[-1]
        prev_text, text = join_words(prev), join_words(cue)
        prev_duration = prev[-1]["end"] - prev[0]["start"]
        cue_duration = cue[-1]["end"] - cue[0]["start"]
        tiny_prev = len(prev) < 3 or prev_duration < 0.9 or char_count(prev_text) < 12
        tiny_cue = len(cue) < 3 or cue_duration < 0.9 or char_count(text) < 12
        gap = cue[0]["start"] - prev[-1]["end"]
        if (tiny_prev or tiny_cue) and gap <= pause_threshold:
            combined = prev + cue
            combined_text = join_words(combined)
            span = combined[-1]["end"] - combined[0]["start"]
            if char_count(combined_text) <= max_chars and cps(combined_text, span) <= max_cps * 1.15:
                merged[-1] = combined
                continue
        merged.append(list(cue))
    return merged


def _finalize(cues: List[List[Dict[str, Any]]], max_cps: float,
              min_gap: float = 0.04) -> List[Dict[str, Any]]:
    """生成字幕条目：单调不重叠，必要时向后蚕食间隙补 CPS。"""
    items: List[Dict[str, Any]] = []
    for cue in cues:
        if not cue:
            continue
        start = cue[0]["start"]
        end = cue[-1]["end"]
        if items and start < items[-1]["end"]:
            start = items[-1]["end"]
        if end <= start:
            end = start + 0.2
        items.append({"start": start, "end": end, "words": list(cue)})
    for i, item in enumerate(items):
        nxt = items[i + 1]["start"] if i + 1 < len(items) else None
        text = join_words(item["words"])
        duration = item["end"] - item["start"]
        if duration <= 0:
            duration = 0.2
        if cps(text, duration) > max_cps and nxt is not None:
            needed = char_count(text) / max_cps
            limit = (nxt - min_gap) if nxt else item["end"]
            if needed > duration:
                item["end"] = min(limit, item["start"] + needed)
                if item["end"] < item["start"] + 0.2:
                    item["end"] = item["start"] + 0.2
    return items


def segment_words(words: Iterable[Dict[str, Any]], duration: float = 0.0,
                  max_chars: int = 42, max_lines: int = 2,
                  max_cps: float = 20.0, pause_threshold: float = 0.45
                  ) -> List[Dict[str, Any]]:
    """主入口：词时间戳 → 字幕条目（含换行文本与单调时间轴）。"""
    norm = word_dicts(words)
    if not norm:
        return []
    cues = build_units(norm, pause_threshold)
    max_cue_chars = max_chars * max_lines
    split: List[List[Dict[str, Any]]] = []
    for unit in cues:
        split.extend(split_cue_words(unit, max_chars, max_lines, max_cps))
    split = merge_fragments(split, max_cue_chars, max_cps, pause_threshold)
    items = _finalize(split, max_cps)
    out: List[Dict[str, Any]] = []
    for item in items:
        text = join_words(item["words"])
        if not text:
            continue
        lines = wrap_lines(text, max_chars, max_lines)
        start, end = item["start"], item["end"]
        if duration > 0:
            start = max(0.0, min(start, duration))
            end = max(start + 0.1, min(end, duration))
        out.append({
            "start": round(start, 3),
            "end": round(end, 3),
            "text": "\n".join(lines),
            "words": item["words"],
        })
    return textutil.ensure_monotonic(out)


def segments_from_asr(segments: Iterable[Dict[str, Any]], duration: float = 0.0,
                      lang: str = "en", **kwargs: Any) -> List[Dict[str, Any]]:
    """ASR 段落 → 字幕：有词时间戳走词级断句，否则退回段落级。

    lang="zh" 时走中文（CJK）规则，英文规则完全不变。
    """
    cjk = str(lang or "en").lower() in ("zh", "zh-cn", "cmn", "cjk")
    words: List[Dict[str, Any]] = []
    fallback: List[Dict[str, Any]] = []
    for seg in segments:
        seg_words = seg.get("words") or []
        if seg_words:
            words.extend(seg_words)
        else:
            fallback.append(seg)
    if words:
        result = segment_words_cjk(words, duration, **kwargs) if cjk else \
            segment_words(words, duration, **kwargs)
        if result:
            return result
    items = []
    max_chars = int(kwargs.get("max_chars", 18 if cjk else 42))
    max_lines = int(kwargs.get("max_lines", 2))
    budget = max_chars * max_lines
    for seg in fallback:
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        start, end = float(seg.get("start") or 0), float(seg.get("end") or 0)
        if end <= start:
            end = start + 0.5
        chunks = _chunk_text_cjk(text, budget) if cjk else _chunk_text(text, budget)
        span = (end - start) / max(1, len(chunks))
        for i, chunk in enumerate(chunks):
            lines = wrap_lines_cjk(chunk, max_chars, max_lines) if cjk else \
                wrap_lines(chunk, max_chars, max_lines)
            chunk_start = start + span * i
            chunk_end = end if i == len(chunks) - 1 else start + span * (i + 1)
            items.append({"start": round(chunk_start, 3), "end": round(chunk_end, 3),
                          "text": "\n".join(lines)})
    return textutil.ensure_monotonic(items)


def _chunk_text(text: str, budget: int) -> List[str]:
    """无词时间戳时把长段落按词边界切成 ≤budget 的多段，避免丢字。"""
    text = " ".join(text.split())
    if char_count(text) <= budget:
        return [text]
    words = text.split(" ")
    chunks: List[str] = []
    current: List[str] = []
    for word in words:
        candidate = " ".join(current + [word])
        if current and char_count(candidate) > budget:
            chunks.append(" ".join(current))
            current = [word]
        else:
            current.append(word)
    if current:
        chunks.append(" ".join(current))
    return chunks


# ------------------------------------------------------------------ 中文（CJK）

CJK_MAX_CHARS = 18          # 每行约 18 个汉字
CJK_MAX_LINES = 2
CJK_MAX_CPS = 12.0          # 汉字/秒（建议 9–12）
CJK_PAUSE = 0.4             # 停顿切分阈值（秒）
CJK_SENTENCE_END = "。！？；!?;"
CJK_CLAUSE_PUNCT = "，、；：,;:"
_TRAIL_QUOTES = "\"'”’)）】」』"


def cjk_char_count(text: str) -> int:
    """中文按字符计数：去掉空白后逐个字符。"""
    return len(re.sub(r"\s+", "", text or ""))


def cjk_cps(text: str, duration: float) -> float:
    if duration <= 0:
        return float("inf")
    return cjk_char_count(text) / duration


def _cjk_join(words: Sequence[Dict[str, Any]]) -> str:
    return "".join(w["word"].strip() for w in words).strip()


def _cjk_ends(token: str, marks: str) -> bool:
    stripped = token.rstrip(_TRAIL_QUOTES)
    return bool(stripped) and stripped[-1] in marks


def build_units_cjk(words: Sequence[Dict[str, Any]],
                    pause_threshold: float = CJK_PAUSE) -> List[List[Dict[str, Any]]]:
    """按中文句末/句中标点或 >pause 停顿切成句子单元。"""
    units: List[List[Dict[str, Any]]] = []
    current: List[Dict[str, Any]] = []
    for i, w in enumerate(words):
        current.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        gap = (nxt["start"] - w["end"]) if nxt else 0.0
        if (_cjk_ends(w["word"], CJK_SENTENCE_END)
                or _cjk_ends(w["word"], CJK_CLAUSE_PUNCT)
                or nxt is None or gap > pause_threshold):
            if current:
                units.append(current)
                current = []
    if current:
        units.append(current)
    return units


def _cjk_split_score(words: Sequence[Dict[str, Any]], i: int, budget: int,
                     max_cps: float) -> Optional[float]:
    left, right = words[:i + 1], words[i + 1:]
    if not left or not right:
        return None
    left_text = _cjk_join(left)
    size = cjk_char_count(left_text)
    if size > budget:
        return None
    gap = right[0]["start"] - left[-1]["end"]
    span = max(0.01, left[-1]["end"] - left[0]["start"])
    score = 0.0
    if _cjk_ends(left[-1]["word"], CJK_SENTENCE_END):
        score += 6.0
    elif _cjk_ends(left[-1]["word"], CJK_CLAUSE_PUNCT):
        score += 3.0
    if gap >= 0.2:
        score += 2.0
    score -= abs(size - budget * 0.55) / budget * 2.0
    left_cps = cjk_cps(left_text, span)
    if left_cps > max_cps:
        score -= (left_cps - max_cps) / max_cps * 3.0
    return score


def wrap_lines_cjk(text: str, max_chars: int = CJK_MAX_CHARS,
                   max_lines: int = 2) -> List[str]:
    """中文折行：优先标点后断，其次按字符数折半，绝不丢字。"""
    text = re.sub(r"\s+", "", text or "")
    if cjk_char_count(text) <= max_chars or max_lines <= 1:
        return [text]
    best: Optional[tuple] = None
    for i, ch in enumerate(text):
        if ch in CJK_SENTENCE_END + CJK_CLAUSE_PUNCT:
            first, second = text[:i + 1], text[i + 1:]
            if not first or not second:
                continue
            if cjk_char_count(first) > max_chars or cjk_char_count(second) > max_chars:
                continue
            score = abs(cjk_char_count(first) - cjk_char_count(second))
            if best is None or score < best[0]:
                best = (score, first, second)
    if best is not None:
        return [best[1], best[2]]
    target = len(text) // 2
    split = target
    for probe in range(max(1, target - 4), min(len(text), target + 5)):
        if text[probe] == " ":
            split = probe
            break
    first, second = text[:split].strip(), text[split:].strip()
    if not first or not second:
        return [text]
    return [first, second]


def split_cue_words_cjk(words: Sequence[Dict[str, Any]], max_chars: int = CJK_MAX_CHARS,
                        max_lines: int = CJK_MAX_LINES,
                        max_cps: float = CJK_MAX_CPS) -> List[List[Dict[str, Any]]]:
    budget = max_chars * max_lines
    text = _cjk_join(words)
    if cjk_char_count(text) <= max_chars or len(words) < 2:
        return [list(words)]
    if cjk_char_count(text) <= budget:
        lines = wrap_lines_cjk(text, max_chars, max_lines)
        if len(lines) <= max_lines and all(cjk_char_count(ln) <= max_chars for ln in lines):
            return [list(words)]
    best_i, best_score = None, None
    for i in range(len(words) - 1):
        score = _cjk_split_score(words, i, budget, max_cps)
        if score is not None and (best_score is None or score > best_score):
            best_i, best_score = i, score
    if best_i is None:
        acc: List[Dict[str, Any]] = []
        for w in words:
            if acc and cjk_char_count(_cjk_join(acc + [w])) > budget:
                break
            acc.append(w)
        best_i = max(0, len(acc) - 1)
    return split_cue_words_cjk(words[:best_i + 1], max_chars, max_lines, max_cps) + \
        split_cue_words_cjk(words[best_i + 1:], max_chars, max_lines, max_cps)


def merge_fragments_cjk(cues: List[List[Dict[str, Any]]], max_chars: int,
                        max_cps: float,
                        pause_threshold: float) -> List[List[Dict[str, Any]]]:
    """合并过短中文碎片（<6 字 或 <0.6s），避免闪屏。"""
    if not cues:
        return cues
    merged: List[List[Dict[str, Any]]] = []
    for cue in cues:
        if not merged:
            merged.append(list(cue))
            continue
        prev = merged[-1]
        prev_text, text = _cjk_join(prev), _cjk_join(cue)
        prev_duration = prev[-1]["end"] - prev[0]["start"]
        cue_duration = cue[-1]["end"] - cue[0]["start"]
        tiny_prev = cjk_char_count(prev_text) < 6 or prev_duration < 0.6
        tiny_cue = cjk_char_count(text) < 6 or cue_duration < 0.6
        gap = cue[0]["start"] - prev[-1]["end"]
        if (tiny_prev or tiny_cue) and gap <= pause_threshold:
            combined = prev + cue
            combined_text = _cjk_join(combined)
            span = combined[-1]["end"] - combined[0]["start"]
            if (cjk_char_count(combined_text) <= max_chars
                    and cjk_cps(combined_text, span) <= max_cps * 1.15):
                merged[-1] = combined
                continue
        merged.append(list(cue))
    return merged


def _finalize_cjk(cues: List[List[Dict[str, Any]]], max_cps: float,
                  min_gap: float = 0.04) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for cue in cues:
        if not cue:
            continue
        start, end = cue[0]["start"], cue[-1]["end"]
        if items and start < items[-1]["end"]:
            start = items[-1]["end"]
        if end <= start:
            end = start + 0.2
        items.append({"start": start, "end": end, "words": list(cue)})
    for i, item in enumerate(items):
        nxt = items[i + 1]["start"] if i + 1 < len(items) else None
        text = _cjk_join(item["words"])
        duration = max(0.2, item["end"] - item["start"])
        if cjk_cps(text, duration) > max_cps and nxt is not None:
            needed = cjk_char_count(text) / max_cps
            if needed > duration:
                item["end"] = min(nxt - min_gap, item["start"] + needed)
                if item["end"] < item["start"] + 0.2:
                    item["end"] = item["start"] + 0.2
    return items


def segment_words_cjk(words: Iterable[Dict[str, Any]], duration: float = 0.0,
                      max_chars: int = CJK_MAX_CHARS, max_lines: int = CJK_MAX_LINES,
                      max_cps: float = CJK_MAX_CPS,
                      pause_threshold: float = CJK_PAUSE) -> List[Dict[str, Any]]:
    """中文主入口：词时间戳 → 字幕条目（CJK 行宽/CPS/停顿规则）。"""
    norm = word_dicts(words)
    if not norm:
        return []
    units = build_units_cjk(norm, pause_threshold)
    max_cue_chars = max_chars * max_lines
    split: List[List[Dict[str, Any]]] = []
    for unit in units:
        split.extend(split_cue_words_cjk(unit, max_chars, max_lines, max_cps))
    split = merge_fragments_cjk(split, max_cue_chars, max_cps, pause_threshold)
    items = _finalize_cjk(split, max_cps)
    out: List[Dict[str, Any]] = []
    for item in items:
        text = _cjk_join(item["words"])
        if not text:
            continue
        lines = wrap_lines_cjk(text, max_chars, max_lines)
        start, end = item["start"], item["end"]
        if duration > 0:
            start = max(0.0, min(start, duration))
            end = max(start + 0.1, min(end, duration))
        out.append({
            "start": round(start, 3),
            "end": round(end, 3),
            "text": "\n".join(lines),
            "words": item["words"],
        })
    return textutil.ensure_monotonic(out)


def _chunk_text_cjk(text: str, budget: int) -> List[str]:
    """无词时间戳时按字数切段，优先在标点后断开。"""
    text = re.sub(r"\s+", "", text or "")
    if cjk_char_count(text) <= budget:
        return [text]
    chunks: List[str] = []
    pos = 0
    while pos < len(text):
        end = min(len(text), pos + budget)
        if end < len(text):
            cut = end
            for probe in range(end, max(pos + 1, end - 6), -1):
                if text[probe - 1] in CJK_SENTENCE_END + CJK_CLAUSE_PUNCT:
                    cut = probe
                    break
            end = cut
        chunks.append(text[pos:end])
        pos = end
    return chunks
