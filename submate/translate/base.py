"""翻译通道基类与测试用假通道。"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

CJK_POOL = "这是一个用于测试的译文片段博物馆开放于一十九百八十二年收藏了来自世界各地的器物"


class Translator:
    channel = "base"
    label = "基础"
    online = False

    def is_ready(self) -> Dict[str, Any]:
        return {"ready": False, "detail": "未实现", "channel": self.channel}

    def translate_batch(self, texts: List[str]) -> List[str]:
        raise NotImplementedError

    def release(self) -> None:
        return None

    def info(self) -> Dict[str, Any]:
        status = dict(self.is_ready())
        status.update({"channel": self.channel, "label": self.label, "online": self.online})
        return status


class NoneTranslator(Translator):
    """不翻译：仅保留英文，双语导出自动退化为单语。"""

    channel = "none"
    label = "不翻译（仅英文）"

    def is_ready(self) -> Dict[str, Any]:
        return {"ready": True, "detail": "关闭翻译通道", "channel": self.channel}

    def translate_batch(self, texts: List[str]) -> List[str]:
        return ["" for _ in texts]


class FakeTranslator(Translator):
    """确定性假翻译：长度近似、保留占位符，用于测试与演示。"""

    channel = "fake"
    label = "假翻译（测试用）"

    def __init__(self, ratio: float = 1 / 3.0, fail_at: Optional[int] = None) -> None:
        self.ratio = ratio
        self.fail_at = fail_at
        self.calls: List[List[str]] = []

    def is_ready(self) -> Dict[str, Any]:
        return {"ready": True, "detail": "假通道", "channel": self.channel}

    def translate_batch(self, texts: List[str]) -> List[str]:
        self.calls.append(list(texts))
        out: List[str] = []
        for i, text in enumerate(texts):
            if self.fail_at is not None and i == self.fail_at:
                raise RuntimeError("假翻译通道人为失败")
            tokens = re.findall(r"@@\s*\d+\s*@@", text)
            size = max(2, int(round(len(text) * self.ratio)))
            base = (CJK_POOL * 8)[:size]
            if tokens:
                base = base + "".join(tokens)
            out.append(base)
        return out
