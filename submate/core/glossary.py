"""术语表：占位符替换 + 回填，避免专有名词被翻错。"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

TOKEN = "@@%d@@"
TOKEN_RE = re.compile(r"@{1,2}\s*(\d{1,3})\s*@{1,2}")


def _pattern(term: str) -> re.Pattern:
    escaped = re.escape(term)
    if re.match(r"^[A-Za-z]", term):
        return re.compile(r"\b%s\b" % escaped, re.IGNORECASE)
    return re.compile(escaped)


def apply(text: str, entries: List[Dict[str, Any]]
          ) -> Tuple[str, Dict[str, str]]:
    """把术语替换成占位符，返回（替换后文本，占位符→译文映射）。"""
    mapping: Dict[str, str] = {}
    result = text
    for entry in entries:
        source = (entry.get("source") or "").strip()
        target = (entry.get("target") or "").strip()
        if not source or not target:
            continue
        pattern = _pattern(source)
        if not pattern.search(result):
            continue
        index = len(mapping)
        token = TOKEN % index
        result = pattern.sub(token, result)
        mapping[token] = target
    return result, mapping


def restore(text: str, mapping: Dict[str, str]) -> str:
    """把译文里的占位符（含模型改写变体）回填为目标术语。"""
    if not mapping:
        return text

    def repl(match: re.Match) -> str:
        token = TOKEN % int(match.group(1))
        return mapping.get(token, match.group(0))

    out = TOKEN_RE.sub(repl, text)
    for token, target in mapping.items():
        out = out.replace(token, target)
    return out


def leftovers(text: str) -> List[str]:
    return [m.group(0) for m in TOKEN_RE.finditer(text)]
