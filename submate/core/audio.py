"""ffmpeg 封装：探测时长、解码为 16k 单声道 wav（ASR 输入）。"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, Optional

_ffmpeg_exe: Optional[str] = None


def ffmpeg_exe() -> str:
    """优先 imageio-ffmpeg 自带二进制，其次系统 PATH。"""
    global _ffmpeg_exe
    if _ffmpeg_exe:
        return _ffmpeg_exe
    try:
        import imageio_ffmpeg

        _ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        if _ffmpeg_exe and Path(_ffmpeg_exe).exists():
            return _ffmpeg_exe
    except Exception:
        pass
    found = shutil.which("ffmpeg")
    if found:
        _ffmpeg_exe = found
        return found
    raise RuntimeError("未找到 ffmpeg，请安装 imageio-ffmpeg 或把 ffmpeg 加入 PATH")


def ffprobe_exe() -> Optional[str]:
    """ffprobe 可选：缺失时用 ffmpeg stderr 解析时长。"""
    ff = ffmpeg_exe()
    candidate = Path(ff).with_name("ffprobe" + (".exe" if os.name == "nt" else ""))
    if candidate.exists():
        return str(candidate)
    return shutil.which("ffprobe")


def _run(cmd: list, timeout: float = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
    )


_DUR_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)")


def probe_duration(media_path: str) -> float:
    """返回媒体时长秒；优先 ffprobe，回退解析 ffmpeg 输出。"""
    path = Path(media_path)
    if not path.exists():
        raise FileNotFoundError("文件不存在：%s" % media_path)
    probe = ffprobe_exe()
    if probe:
        proc = _run(
            [probe, "-v", "error", "-show_entries", "format=duration",
             "-of", "json", str(path)]
        )
        if proc.returncode == 0:
            try:
                data = json.loads(proc.stdout.decode("utf-8", "replace") or "{}")
                duration = float(data.get("format", {}).get("duration") or 0)
                if duration > 0:
                    return duration
            except (ValueError, TypeError):
                pass
    proc = _run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], timeout=60)
    text = proc.stderr.decode("utf-8", "replace")
    m = _DUR_RE.search(text)
    if m:
        h, mi, s = m.groups()
        return int(h) * 3600 + int(mi) * 60 + float(s)
    raise RuntimeError("无法读取媒体时长：%s" % media_path)


def probe_info(media_path: str) -> Dict[str, Any]:
    path = Path(media_path)
    return {
        "path": str(path.resolve()),
        "name": path.name,
        "size": path.stat().st_size if path.exists() else 0,
        "duration": probe_duration(str(path)) if path.exists() else 0.0,
    }


def decode_to_wav(media_path: str, out_wav: Optional[str] = None,
                  sample_rate: int = 16000,
                  cancel_check: Optional[Callable[[], None]] = None) -> str:
    """解码为 ASR 需要的 16kHz 单声道 PCM wav，返回 wav 路径。

    cancel_check 每 100ms 轮询一次，命中即终止 ffmpeg 进程（配合取消 <3s）。
    """
    src = str(Path(media_path))
    target = out_wav or tempfile.mkstemp(prefix="submate-", suffix=".wav")[1]
    cmd = [
        ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
        "-i", src, "-vn", "-ac", "1", "-ar", str(sample_rate),
        "-acodec", "pcm_s16le", target,
    ]
    proc = subprocess.Popen(
        cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
    )
    try:
        while proc.poll() is None:
            if cancel_check is not None:
                try:
                    cancel_check()
                except Exception:
                    proc.kill()
                    proc.wait(timeout=5)
                    raise
            try:
                proc.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                pass
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
    stderr = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", "replace")
    if proc.returncode != 0 or not Path(target).exists() or Path(target).stat().st_size == 0:
        raise RuntimeError("音频解码失败：%s" % (stderr.strip()[-500:] or "ffmpeg 返回非 0"))
    return target


def audio_stream_ok(media_path: str) -> bool:
    try:
        return probe_duration(media_path) > 0
    except Exception:
        return False
