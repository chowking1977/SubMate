"""ASR 引擎抽象：faster-whisper 真引擎 + 供测试/无模型环境使用的假引擎。"""
from __future__ import annotations

import gc
import os
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional

from ..config import models_dir


class AsrError(RuntimeError):
    pass


class CancelToken:
    """可取消令牌：管线各处轮询。"""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise Cancelled()

    def sleep(self, seconds: float) -> None:
        """可中断等待（用于轮询式取消，保证 3s 内响应）。"""
        step = 0.05
        waited = 0.0
        while waited < seconds:
            self.raise_if_cancelled()
            self._event.wait(min(step, seconds - waited))
            waited += step


class Cancelled(Exception):
    pass


def _emit_word_timestamps(words: Iterable[Any]) -> List[Dict[str, Any]]:
    out = []
    for w in words or []:
        token = getattr(w, "word", None)
        if token is None and isinstance(w, dict):
            token = w.get("word")
        start = getattr(w, "start", None)
        end = getattr(w, "end", None)
        if isinstance(w, dict):
            start = w.get("start", start)
            end = w.get("end", end)
        out.append({"word": token, "start": start, "end": end})
    return out


class FasterWhisperEngine:
    """faster-whisper 封装；模型按需加载并缓存。"""

    name = "faster-whisper"

    def __init__(self, model_size: str = "base.en", model_root: Optional[str] = None,
                 device: str = "cpu", compute_type: str = "int8") -> None:
        self.model_size = model_size
        self.model_root = Path(model_root) if model_root else models_dir()
        self.device = device
        self.compute_type = compute_type
        self._model = None
        self._lock = threading.Lock()

    @property
    def model_path(self) -> Path:
        return self.model_root / self.model_size

    def is_ready(self) -> bool:
        return self.model_path.exists() or bool(os.environ.get("WHISPER_ALLOW_DOWNLOAD"))

    def load(self):
        with self._lock:
            if self._model is not None:
                return self._model
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:  # pragma: no cover - 依赖缺失路径
                raise AsrError("未安装 faster-whisper：%s" % exc)
            local_only = self.model_path.exists()
            source = str(self.model_path) if local_only else self.model_size
            try:
                self._model = WhisperModel(
                    source, device=self.device, compute_type=self.compute_type,
                    local_files_only=local_only, download_root=str(self.model_root),
                )
            except Exception as exc:  # pragma: no cover - 需要真实模型
                raise AsrError(
                    "加载模型 %s 失败：%s（请把模型放到 %s）" % (
                        self.model_size, exc, self.model_path)
                )
            return self._model

    def release(self) -> None:
        with self._lock:
            self._model = None
        gc.collect()

    def transcribe(self, wav_path: str, language: str = "en",
                   tokens: Optional[CancelToken] = None) -> Iterator[Dict[str, Any]]:
        """流式产出转写片段（含词时间戳）。"""
        model = self.load()
        segments, info = model.transcribe(
            wav_path,
            language=language or None,
            beam_size=5,
            word_timestamps=True,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            condition_on_previous_text=False,
        )
        for seg in segments:
            if tokens is not None:
                tokens.raise_if_cancelled()
            yield {
                "start": float(seg.start),
                "end": float(seg.end),
                "text": (seg.text or "").strip(),
                "words": _emit_word_timestamps(getattr(seg, "words", []) or []),
            }


class FakeEngine:
    """确定性假引擎：按音频时长生成可断句的英文词流，用于测试与无模型演示。

    不读取音频内容，只把 duration 均分成词；metadata 里用 deterministic 标记，
    生产环境不会自动启用（需显式 SUBMATE_ENGINE=fake 或构造时传入）。
    """

    name = "fake"

    TEXT = (
        "The museum opened in nineteen eighty two. It holds more than ten thousand "
        "objects from all over the world, and the collection keeps growing every year. "
        "Visitors often ask why the lights are so dim. Because the paper is fragile, "
        "we keep the room dark and rotate the exhibits twice a year. "
        "If you want to see the archive, please book a guided tour in advance."
    )

    def __init__(self, model_size: str = "base.en", words_per_second: float = 2.4,
                 delay: float = 0.0) -> None:
        self.model_size = model_size
        self.words_per_second = words_per_second
        self.delay = delay

    def is_ready(self) -> bool:
        return True

    def load(self):
        return self

    def release(self) -> None:
        return None

    def transcribe(self, wav_path: str, language: str = "en",
                   tokens: Optional[CancelToken] = None,
                   duration: Optional[float] = None) -> Iterator[Dict[str, Any]]:
        if duration is None:
            from .audio import probe_duration
            duration = probe_duration(wav_path)
        words: List[Dict[str, Any]] = []
        tokens_list = self.TEXT.split(" ")
        t = 0.3
        step = 1.0 / self.words_per_second
        expected = max(1, int(duration * self.words_per_second))
        pause = (self.delay / expected) if self.delay else 0.0
        i = 0
        while t < duration - 0.05:
            token = tokens_list[i % len(tokens_list)]
            end = min(duration, t + step * 0.86)
            words.append({"word": token, "start": round(t, 3), "end": round(end, 3)})
            t += step
            i += 1
            if tokens is not None:
                tokens.raise_if_cancelled()
            if pause:
                if tokens is not None:
                    tokens.sleep(pause)
                else:
                    import time
                    time.sleep(pause)
            if len(words) % 12 == 0:
                chunk = words[-12:]
                text = " ".join(w["word"] for w in chunk)
                yield {
                    "start": chunk[0]["start"], "end": chunk[-1]["end"],
                    "text": text, "words": list(chunk),
                }
        if words:
            chunk = words[-(len(words) % 12 or 12):]
            text = " ".join(w["word"] for w in chunk)
            yield {
                "start": chunk[0]["start"], "end": chunk[-1]["end"],
                "text": text, "words": list(chunk),
            }


def make_engine(model_size: str = "base.en", kind: Optional[str] = None,
                **kwargs: Any):
    kind = (kind or os.environ.get("SUBMATE_ENGINE") or "whisper").lower()
    if kind in ("fake", "mock"):
        kwargs.setdefault("delay", float(os.environ.get("SUBMATE_FAKE_DELAY", "0") or 0))
        return FakeEngine(model_size=model_size, **kwargs)
    return FasterWhisperEngine(model_size=model_size, **kwargs)


def engine_status(model_size: str = "base.en") -> Dict[str, Any]:
    engine = FasterWhisperEngine(model_size=model_size)
    try:
        import faster_whisper  # noqa: F401
        installed = True
        detail = "faster-whisper 已安装"
    except ImportError:
        installed = False
        detail = "未安装 faster-whisper"
    ready = engine.model_path.exists()
    return {
        "installed": installed,
        "model": model_size,
        "model_present": ready,
        "model_path": str(engine.model_path),
        "detail": detail if installed else detail,
        "hint": "" if ready else "模型未下载：将 %s 目录放入 %s" % (model_size, models_dir()),
    }
