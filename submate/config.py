"""运行期配置与路径解析。"""
from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "SubMate"
VERSION = "1.0.0"

BASE_DIR = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """数据目录，可用 SUBMATE_DATA 覆盖（默认工程下 data/）。"""
    raw = os.environ.get("SUBMATE_DATA")
    path = Path(raw).expanduser().resolve() if raw else BASE_DIR / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def models_dir() -> Path:
    """离线模型目录，可用 SUBMATE_MODELS 覆盖。"""
    raw = os.environ.get("SUBMATE_MODELS")
    path = Path(raw).expanduser().resolve() if raw else BASE_DIR / "models"
    path.mkdir(parents=True, exist_ok=True)
    return path


def exports_dir() -> Path:
    raw = os.environ.get("SUBMATE_EXPORTS")
    path = Path(raw).expanduser().resolve() if raw else data_dir() / "exports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return data_dir() / "submate.db"


def lock_path() -> Path:
    return data_dir() / "server.lock"


def state_path() -> Path:
    return data_dir() / "server.json"


DEFAULT_SETTINGS = {
    "asr_model": "base.en",          # tiny / base / small（tiny.en base.en small.en）
    "language": "en",
    "source_lang": "en",             # en / zh（项目默认源语言）
    "max_chars_per_line": "42",
    "max_lines": "2",
    "max_cps": "20",
    "pause_threshold": "0.45",
    "translate_channel": "none",
    "translate_order": "en_first",   # 双语字幕行序（相对源语言）
    "openai_base_url": "http://127.0.0.1:11434/v1",
    "openai_model": "qwen2.5:7b",
    "openai_api_key": "",
    "online_confirmed": "0",         # 在线通道二次确认标记
    "opus_ct2_dir": "",              # 已转换的 CT2 模型目录
    "export_dir": "",
    "ui_lang": "zh",                 # 界面语言 zh / en
}

# 支持的 ASR 模型档位
ASR_MODELS = ("tiny.en", "base.en", "small.en", "tiny", "base", "small")

# 源语言预设：默认模型 + 断句参数（中文走 CJK 规则）
LANG_PRESETS = {
    "en": {
        "label": "English",
        "asr_model": "base.en",
        "max_chars_per_line": 42,
        "max_lines": 2,
        "max_cps": 20.0,
        "pause_threshold": 0.45,
        "worker": "en",
    },
    "zh": {
        "label": "中文",
        "asr_model": "small",
        "max_chars_per_line": 18,
        "max_lines": 2,
        "max_cps": 12.0,
        "pause_threshold": 0.40,
        "worker": "cjk",
    },
}

# 允许的媒体扩展名
MEDIA_EXTS = (
    ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma",
    ".mp4", ".mkv", ".mov", ".avi", ".webm", ".ts", ".m4v",
)
