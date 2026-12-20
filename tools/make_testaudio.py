"""生成测试音频（ffmpeg lavfi 正弦波），用于离线自测；输出目录不进仓库。"""
from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

from submate.core.audio import ffmpeg_exe


def make_audio(path: Path, seconds: float = 8.0, freq: int = 440) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "sine=frequency=%d:duration=%.3f" % (freq, seconds),
        "-ac", "1", "-ar", "16000", str(path),
    ]
    subprocess.run(cmd, check=True)
    return path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="testdata")
    parser.add_argument("--seconds", type=float, default=8.0)
    parser.add_argument("--count", type=int, default=1)
    args = parser.parse_args()
    out = Path(args.out)
    for i in range(args.count):
        name = "sample.wav" if args.count == 1 else "sample_%02d.wav" % (i + 1)
        path = make_audio(out / name, args.seconds + i * 0.5)
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
