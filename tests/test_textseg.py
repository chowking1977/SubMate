"""断句规则测试。"""
from __future__ import annotations

from submate.core.textseg import (
    build_units, char_count, cps, is_function_word, join_words, merge_fragments,
    segment_words, wrap_lines,
)


def mkwords(text: str, start: float = 0.0, step: float = 0.35, gap_at=None):
    gap_at = gap_at or {}
    words = []
    t = start
    for i, token in enumerate(text.split(" ")):
        if i in gap_at:
            t += gap_at[i]
        words.append({"word": token, "start": round(t, 3), "end": round(t + step * 0.9, 3)})
        t += step
    return words


def test_sentence_end_punctuation_splits():
    words = mkwords("The museum opened in 1982. It holds many objects.")
    units = build_units(words, pause_threshold=0.45)
    assert len(units) == 2
    assert join_words(units[0]) == "The museum opened in 1982."
    assert join_words(units[1]) == "It holds many objects."


def test_pause_over_threshold_splits():
    words = mkwords("We keep the room dark", gap_at={5: 0.6})
    words += mkwords("because paper is fragile", start=words[-1]["end"] + 0.62)
    units = build_units(words, pause_threshold=0.45)
    assert len(units) == 2


def test_small_pause_does_not_split():
    words = mkwords("one small pause here", gap_at={2: 0.2})
    units = build_units(words, pause_threshold=0.45)
    assert len(units) == 1


def test_cue_length_and_line_rules():
    long_text = (
        "The committee reviewed every proposal that arrived before the deadline and "
        "decided to postpone the final vote until the spring session next year."
    )
    cues = segment_words(mkwords(long_text, step=0.2), duration=40)
    assert len(cues) >= 2
    for cue in cues:
        lines = cue["text"].split("\n")
        assert len(lines) <= 2
        for line in lines:
            assert char_count(line) <= 42, line
        assert char_count(cue["text"]) <= 84


def test_no_line_starts_with_hard_function_word():
    """折行的第二行禁止以硬虚词开头；条首允许 and/but 等并列连词（字幕惯例）。"""
    text = (
        "Visitors often ask why the lights are so dim, and the guide explains that "
        "the paper is fragile and needs protection from the light."
    )
    cues = segment_words(mkwords(text, step=0.25), duration=40)
    hard = {"the", "a", "an", "of", "to", "in", "is", "are", "with", "from", "was"}
    cue_head_ok = {"and", "but", "or", "so", "because", "if", "when", "that"}
    for cue in cues:
        lines = cue["text"].split("\n")
        if len(lines) > 1:
            assert lines[1].split(" ")[0].strip().lower() not in hard, cue["text"]
        first = lines[0].split(" ")[0].strip().lower().strip(",")
        assert first not in (hard - cue_head_ok), (first, cue["text"])


def test_wrap_lines_two_lines_balanced():
    lines = wrap_lines("It holds more than ten thousand objects from all over the world,", 42, 2)
    assert len(lines) == 2
    assert all(len(line) <= 42 for line in lines)
    assert abs(len(lines[0]) - len(lines[1])) <= 12


def test_wrap_single_line_when_short():
    assert wrap_lines("Short line.", 42, 2) == ["Short line."]


def test_merge_fragments_absorbs_tiny_cue():
    sentence = mkwords("This is a complete sentence with enough words.")
    tiny = mkwords("Oh.", start=sentence[-1]["end"] + 0.1, step=0.2)
    cues = segment_words(sentence + tiny, duration=30)
    assert len(cues) == 1
    assert cues[0]["text"].endswith("Oh.")


def test_timeline_monotonic_and_not_overlapping():
    text = (
        "First sentence here. Second sentence follows right after. "
        "Third one closes the paragraph."
    )
    cues = segment_words(mkwords(text, step=0.3), duration=60)
    prev_end = -1
    for cue in cues:
        assert cue["start"] >= 0
        assert cue["end"] > cue["start"]
        assert cue["start"] >= prev_end - 1e-9
        prev_end = cue["end"]


def test_cps_extension_uses_following_gap():
    words = mkwords("Supercalifragilistic words come fast now")
    words += mkwords("next cue", start=words[-1]["end"] + 2.0)
    cues = segment_words(words, duration=30, max_cps=20)
    first = cues[0]
    assert cps(first["text"].replace("\n", " "), first["end"] - first["start"]) <= 20.5


def test_duration_clamped_to_media():
    cues = segment_words(mkwords("Words near the tail of the file"), duration=1.0)
    assert cues
    for cue in cues:
        assert cue["end"] <= 1.0 + 1e-6


def test_function_word_classification():
    assert is_function_word("the")
    assert is_function_word("Because")
    assert not is_function_word("museum")


def test_no_words_dropped_or_lines_overflowed():
    """回归：折行不得吞词，也不得产生超宽行。"""
    text = (
        "It holds more than ten thousand objects from all over the world, and the "
        "collection keeps growing every year."
    )
    cues = segment_words(mkwords(text, step=0.4), duration=60)
    joined = " ".join(" ".join(cue["text"].split("\n")) for cue in cues).split()
    assert [word for word in text.split() if word not in joined] == []
    for cue in cues:
        for line in cue["text"].split("\n"):
            assert char_count(line) <= 42, line


def test_paragraph_kept_intact():
    text = (
        "The committee reviewed every proposal that arrived before the deadline and "
        "decided to postpone the final vote until the spring session next year because "
        "several members were absent. Visitors often ask why the lights are so dim."
    )
    cues = segment_words(mkwords(text, step=0.25), duration=90)
    joined = " ".join(" ".join(cue["text"].split("\n")) for cue in cues).split()
    assert joined == text.split()


def test_empty_input_returns_empty():
    assert segment_words([]) == []


def test_merge_rejects_when_over_budget():
    long_a = mkwords("a" * 20 + " words words words")
    cues = [[{"word": "alpha", "start": 0, "end": 0.5}] * 2,
            [{"word": "beta", "start": 10, "end": 10.5}] * 2]
    merged = merge_fragments(cues, max_chars=5, max_cps=20, pause_threshold=0.45)
    assert len(merged) == 2
    _ = long_a
