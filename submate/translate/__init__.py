"""翻译通道注册与句群翻译编排。"""
from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, Optional, Sequence

from ..core import glossary as glossary_mod
from ..core import grouping
from ..core.text import normalize_space
from ..core import db
from .base import FakeTranslator, NoneTranslator, Translator
from .ct2_opus import Ct2OpusTranslator, model_root as ct2_root
from .openai_compat import OpenAICompatTranslator

__all__ = [
    "Translator", "NoneTranslator", "FakeTranslator", "Ct2OpusTranslator",
    "OpenAICompatTranslator", "get_translator", "available_channels",
    "translate_segments",
]

CHANNELS = ("none", "ct2-opus", "openai-compatible")


def direction_for(source_lang: Optional[str]) -> str:
    """英文源 → en-zh；中文源 → zh-en。"""
    return "zh-en" if str(source_lang or "en").lower() in (
        "zh", "zh-cn", "cmn", "chinese") else "en-zh"


def target_lang_for(source_lang: Optional[str]) -> str:
    return "en" if direction_for(source_lang) == "zh-en" else "zh"


def get_translator(channel: str, cfg: Optional[Dict[str, str]] = None,
                   direction: Optional[str] = None) -> Translator:
    cfg = cfg if cfg is not None else db.get_settings()
    channel = (channel or cfg.get("translate_channel") or "none").strip()
    direction = direction or "en-zh"
    if channel == "none":
        return NoneTranslator()
    if channel == "ct2-opus":
        custom = (cfg.get("opus_ct2_dir") or "").strip()
        if direction == "zh-en":
            custom = (cfg.get("opus_zh_en_dir") or "").strip()
        return Ct2OpusTranslator(direction=direction,
                                 root=None if not custom else custom)
    if channel == "openai-compatible":
        return OpenAICompatTranslator(
            base_url=cfg.get("openai_base_url", ""),
            model=cfg.get("openai_model", ""),
            api_key=os.environ.get("SUBMATE_OPENAI_KEY") or cfg.get("openai_api_key", ""),
        )
    if channel in ("fake", "mock"):
        return FakeTranslator()
    raise ValueError("未知翻译通道：%s" % channel)


def available_channels(cfg: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    cfg = cfg if cfg is not None else db.get_settings()
    out = []
    for name in CHANNELS:
        try:
            translator = get_translator(name, cfg)
            info = translator.info()
        except Exception as exc:  # 通道构造失败不应影响列表
            info = {"channel": name, "ready": False, "detail": str(exc)}
        info["channel"] = name
        info["enabled"] = cfg.get("translate_channel") == name
        if name == "ct2-opus":
            # 两个方向各自报告就绪状态，设置页按方向展示
            info["direction"] = "en-zh"
            info["directions"] = {}
            for d in ("en-zh", "zh-en"):
                try:
                    detail = get_translator(name, cfg, direction=d).info()
                except Exception as exc:
                    detail = {"ready": False, "detail": str(exc)}
                info["directions"][d] = detail
        out.append(info)
    return out


def translate_segments(
    segments: Sequence[Dict[str, Any]],
    translator: Translator,
    entries: Optional[List[Dict[str, Any]]] = None,
    max_chars: int = grouping.GROUP_MAX_CHARS,
    progress: Optional[Callable[[float, str], None]] = None,
    cancel_check: Optional[Callable[[], None]] = None,
    source_lang: str = "en",
    target_lang: Optional[str] = None,
) -> Dict[str, Any]:
    """句群翻译并回填，返回统计信息。

    流程：分组（中文按字/按中文标点）→ 术语表占位符 → 送翻 →
    回填术语 → 按源文本长度权重切回各条（目标语言决定切分方式）。
    """
    entries = entries or []
    cjk = direction_for(source_lang) == "zh-en"
    target_lang = target_lang or target_lang_for(source_lang)
    groups = grouping.group_indices(segments, max_chars, cjk=cjk)
    results: Dict[int, str] = {}
    low_quality = 0
    total = len(groups) or 1
    for gi, indices in enumerate(groups):
        if cancel_check:
            cancel_check()
        group = [segments[i] for i in indices]
        text = grouping.join_text(segments, indices, cjk=cjk)
        if not text:
            continue
        masked, mapping = glossary_mod.apply(text, entries)
        translated = translator.translate_batch([masked])
        raw = translated[0] if translated else ""
        restored = glossary_mod.restore(raw, mapping)
        pieces = grouping.distribute(group, restored, target_lang=target_lang)
        for idx, piece in zip(indices, pieces):
            results[idx] = piece
            flag = grouping.quality_flag(segments[idx].get("text") or "", piece,
                                         target_lang=target_lang)
            if flag["low_quality"]:
                low_quality += 1
        if progress:
            progress((gi + 1) / total, "已翻译 %d/%d 个句群" % (gi + 1, total))
    return {
        "groups": len(groups),
        "translated": len([v for v in results.values() if v]),
        "low_quality": low_quality,
        "translations": results,
        "channel": translator.channel,
        "source_lang": "zh" if cjk else "en",
        "target_lang": target_lang,
        "direction": direction_for(source_lang),
    }


def apply_translations(segments: Sequence[Dict[str, Any]],
                       translations: Dict[int, str]) -> List[Dict[str, Any]]:
    out = []
    for i, seg in enumerate(segments):
        item = dict(seg)
        item["translation"] = normalize_space(translations.get(i, ""))
        out.append(item)
    return out
