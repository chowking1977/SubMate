"""离线 CT2 通道：Helsinki-NLP/opus-mt-en-zh → CTranslate2 int8。

流程（按需，首次使用执行）：
1. 从 HuggingFace 下载 opus-mt-en-zh（需联网），逐个文件校验 SHA256；
2. 用 ctranslate2 的 TransformersConverter 转成 int8 CT2 模型；
3. 运行时用 sentencepiece 分词 + ct2 Translator 推理，纯本地、无网络。
许可：Helsinki-NLP/opus-mt-en-zh 为 CC-BY-4.0，需保留署名（见 LICENSE-THIRD-PARTY.md）。
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..config import models_dir
from .base import Translator

HF_REPO = "Helsinki-NLP/opus-mt-en-zh"
LICENSE = "CC-BY-4.0"
ATTRIBUTION = "Helsinki-NLP/opus-mt-en-zh (CC-BY-4.0)"

# 两个方向的离线模型：英→中（默认）与中→英
MODELS: Dict[str, Dict[str, Any]] = {
    "en-zh": {
        "repo": "Helsinki-NLP/opus-mt-en-zh",
        "label": "英→中",
        "src_dir": "opus-mt-en-zh-src",
        "ct2_dir": "opus-mt-en-zh-ct2",
        "manifest": "opus-mt-en-zh.sha256.json",
        "upstream_manifest": "opus-mt-en-zh-upstream.sha256.json",
        "env": "SUBMATE_OPUS_DIR",
        "attribution": "Helsinki-NLP/opus-mt-en-zh (CC-BY-4.0)",
    },
    "zh-en": {
        "repo": "Helsinki-NLP/opus-mt-zh-en",
        "label": "中→英",
        "src_dir": "opus-mt-zh-en-src",
        "ct2_dir": "opus-mt-zh-en-ct2",
        "manifest": "opus-mt-zh-en.sha256.json",
        "upstream_manifest": "opus-mt-zh-en-upstream.sha256.json",
        "env": "SUBMATE_OPUS_ZH_EN_DIR",
        "attribution": "Helsinki-NLP/opus-mt-zh-en (CC-BY-4.0)",
    },
}
DIRECTIONS = tuple(MODELS)
DEFAULT_DIRECTION = "en-zh"

# 运行时实际需要的文件（缺一个都不能推理）
RUNTIME_FILES = ("model.bin", "source.spm", "target.spm", "shared_vocabulary.json")
# 转换产物（在 CT2 目录里）
CT2_FILES = ("model.bin", "config.json", "shared_vocabulary.json", "source.spm", "target.spm")
REQUIRED_FILES = CT2_FILES

# 依赖 → 用途；用于把「为什么没就绪」讲清楚
DEPENDENCIES = (
    ("huggingface_hub", "下载"),
    ("ctranslate2", "转换与推理"),
    ("sentencepiece", "推理分词"),
    ("transformers", "转换"),
    ("torch", "转换"),
)
STEP_DEPS = {
    "download": ("huggingface_hub",),
    "convert": ("ctranslate2", "transformers", "torch"),
    "all": ("huggingface_hub", "ctranslate2", "sentencepiece", "transformers", "torch"),
}
INSTALL_HINT = "pip install -r requirements-extra.txt"
SIZE_HINT = "上游约 300 MB，转换后约 80 MB；转换需 2–3 GB 磁盘"
MANUAL_HINT = "也可在别的机器转换好后，把 models/opus-mt-en-zh-ct2 整个目录拷过来"
MANUAL_HINT_ZH_EN = "也可在别的机器转换好后，把 models/opus-mt-zh-en-ct2 整个目录拷过来"

# 两份清单用途不同，不要混用：
#   manifest           记录 CT2 产物自身的哈希（转换后写入 CT2 目录，用于自检）
#   upstream_manifest  记录上游下载文件的哈希（写入下载暂存目录，用于核对下载内容）
MANIFEST_NAME = MODELS[DEFAULT_DIRECTION]["manifest"]
UPSTREAM_MANIFEST_NAME = MODELS[DEFAULT_DIRECTION]["upstream_manifest"]

# 上游权重文件名（TransformersConverter 必需）；两种格式任一存在即可
WEIGHT_PATTERNS = ("pytorch_model.bin", "model.safetensors")
ALLOW_PATTERNS = ["*.json", "*.spm", "*.txt", "*.bin", "*.safetensors"]


def normalize_direction(direction: Optional[str] = None) -> str:
    value = str(direction or DEFAULT_DIRECTION).strip().lower().replace("_", "-")
    if value in ("zh2en", "zh-en", "zh->en", "cn-en"):
        return "zh-en"
    return "en-zh" if value not in MODELS else value


def model_info(direction: Optional[str] = None) -> Dict[str, Any]:
    return MODELS[normalize_direction(direction)]


def model_root(direction: Optional[str] = None) -> Path:
    info = model_info(direction)
    raw = os.environ.get(info["env"])
    if not raw and info["env"] != "SUBMATE_OPUS_DIR":
        raw = os.environ.get("SUBMATE_OPUS_DIR_" + info["ct2_dir"].upper().replace("-", "_"))
    if raw:
        return Path(raw)
    return models_dir() / info["ct2_dir"]


def source_dir(direction: Optional[str] = None) -> Path:
    return models_dir() / model_info(direction)["src_dir"]


def manual_hint(direction: Optional[str] = None) -> str:
    return MANUAL_HINT_ZH_EN if normalize_direction(direction) == "zh-en" else MANUAL_HINT


def _short(exc: BaseException, limit: int = 200) -> str:
    text = str(exc).strip()
    text = text.splitlines()[0] if text else exc.__class__.__name__
    return text[:limit]


def _has_module(name: str) -> bool:
    """只用 find_spec 探测，不真正 import（torch 很重）。"""
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def missing_deps(step: Optional[str] = None) -> List[str]:
    """按步骤检查依赖；step=None 表示全部（用于状态展示）。"""
    if step is None:
        names = [name for name, _ in DEPENDENCIES]
    else:
        names = list(STEP_DEPS.get(step) or [name for name, _ in DEPENDENCIES])
    return [name for name in names if not _has_module(name)]


def missing_runtime_files(root: Optional[Path] = None,
                          direction: Optional[str] = None) -> List[str]:
    root = Path(root) if root else model_root(direction)
    return [name for name in RUNTIME_FILES if not (root / name).exists()]


def setup_status(root: Optional[Path] = None,
                 direction: Optional[str] = None) -> Dict[str, Any]:
    """某个方向的准备工作状态：缺哪些文件、缺哪些依赖、下一步该做什么。"""
    direction = normalize_direction(direction)
    info = model_info(direction)
    root = Path(root) if root else model_root(direction)
    missing = missing_runtime_files(root)
    deps = missing_deps()
    return {
        "channel": "ct2-opus",
        "direction": direction,
        "label": info["label"],
        "repo": info["repo"],
        "ready": not missing,
        "path": str(root),
        "src_dir": str(source_dir(direction)),
        "missing_files": missing,
        "missing_deps": deps,
        "can_prepare": not deps,
        "install_hint": INSTALL_HINT,
        "size_hint": SIZE_HINT,
        "manual_hint": manual_hint(direction),
        "attribution": info["attribution"],
        "license": LICENSE,
    }


def all_setup_status() -> Dict[str, Dict[str, Any]]:
    return {d: setup_status(direction=d) for d in DIRECTIONS}



def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_manifest(path: Optional[Path] = None) -> Dict[str, str]:
    path = Path(path) if path else model_root() / MANIFEST_NAME
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return {}


def write_manifest(hashes: Dict[str, str], path: Optional[Path] = None) -> Path:
    """写哈希清单。目标目录不存在时先创建（下载结束时 CT2 目录还没生成）。"""
    path = Path(path) if path else model_root() / MANIFEST_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(hashes, indent=2, sort_keys=True), encoding="utf-8")
    return path


def verify_files(root: Optional[Path] = None, expected: Optional[Dict[str, str]] = None,
                 direction: Optional[str] = None) -> Dict[str, Any]:
    """校验 CT2 产物（对照 CT2 目录里的产物清单，而不是上游清单）。"""
    direction = normalize_direction(direction)
    root = root or model_root(direction)
    expected = read_manifest(root / model_info(direction)["manifest"]) \
        if expected is None else expected
    report: Dict[str, Any] = {"root": str(root), "checked": {}, "missing": [], "mismatch": []}
    for name in REQUIRED_FILES:
        path = root / name
        if not path.exists():
            report["missing"].append(name)
            continue
        digest = sha256_file(path)
        want = expected.get(name)
        report["checked"][name] = digest
        if want and want != digest:
            report["mismatch"].append({"name": name, "expected": want, "actual": digest})
    report["ok"] = not report["missing"] and not report["mismatch"]
    report["untracked"] = [n for n in report["checked"] if n not in expected]
    return report


def download(dest: Optional[Path] = None, log=print,
             direction: Optional[str] = None) -> Dict[str, Any]:
    """下载某个方向的上游模型文件（需要 huggingface_hub 与联网）。"""
    direction = normalize_direction(direction)
    info = model_info(direction)
    dest = dest or source_dir(direction)
    dest.mkdir(parents=True, exist_ok=True)
    manual = manual_hint(direction)
    try:
        from huggingface_hub import snapshot_download
    except ImportError as exc:
        raise RuntimeError(
            "下载失败：缺少 huggingface_hub（%s）。请运行 %s，或改用离线拷贝：%s"
            % (_short(exc), INSTALL_HINT, manual))
    log("正在下载 %s → %s" % (info["repo"], dest))
    try:
        snapshot_download(
            repo_id=info["repo"],
            local_dir=str(dest),
            allow_patterns=list(ALLOW_PATTERNS),
        )
    except Exception as exc:  # 网络、代理、鉴权、磁盘都会在这里冒出来
        raise RuntimeError(
            "下载失败（网络/代理/磁盘）：%s。可重试，或改用离线拷贝：%s"
            % (_short(exc), manual))
    hashes = {}
    for item in sorted(dest.rglob("*")):
        if item.is_file() and item.name not in (info["manifest"], info["upstream_manifest"]):
            hashes[item.name] = sha256_file(item)
    manifest = write_manifest(hashes, dest / info["upstream_manifest"])
    if not any(name in hashes for name in WEIGHT_PATTERNS):
        raise RuntimeError(
            "下载结果里没有权重文件（%s），无法转换；请检查网络或上游仓库：%s｜%s"
            % (" / ".join(WEIGHT_PATTERNS), dest, manual))
    log("下载完成，共 %d 个文件，上游清单：%s" % (len(hashes), manifest))
    return {"dir": str(dest), "files": hashes, "manifest": str(manifest),
            "direction": direction}


def convert(src_dir: Optional[Path] = None, dest: Optional[Path] = None, log=print,
            direction: Optional[str] = None) -> Dict[str, Any]:
    """把上游模型转成 CT2 int8，写产物清单，转完自检是否可推理。"""
    direction = normalize_direction(direction)
    info = model_info(direction)
    manual = manual_hint(direction)
    src_dir = src_dir or source_dir(direction)
    dest = dest or model_root(direction)
    missing = missing_deps("convert")
    if missing:
        raise RuntimeError(
            "转换失败：缺少依赖 %s。请运行 %s（torch 约 2 GB）｜%s"
            % ("、".join(missing), INSTALL_HINT, manual))
    try:
        import ctranslate2
    except ImportError as exc:
        raise RuntimeError("转换失败：无法导入 ctranslate2（%s）" % _short(exc))
    if not (src_dir / "config.json").exists():
        raise RuntimeError(
            "转换失败：源模型目录不完整（%s），请先执行下载" % src_dir)
    if not any((src_dir / name).exists() for name in WEIGHT_PATTERNS):
        raise RuntimeError(
            "转换失败：源目录缺少权重（%s），请重新下载：%s"
            % (" / ".join(WEIGHT_PATTERNS), src_dir))
    dest.mkdir(parents=True, exist_ok=True)
    free_mb = shutil.disk_usage(str(dest)).free // (1 << 20)
    if free_mb < 800:
        raise RuntimeError(
            "转换失败：磁盘空间不足（%s 所在分区仅剩 %d MB，至少需要约 800 MB）"
            % (dest, free_mb))
    log("正在转换 %s → %s（int8）" % (src_dir, dest))
    converter = ctranslate2.converters.TransformersConverter(
        str(src_dir), copy_files=["source.spm", "target.spm"])
    try:
        converter.convert(str(dest), quantization="int8", force=True)
    except Exception as exc:
        raise RuntimeError(
            "转换失败：%s。常见原因：缺少 torch/transformers、磁盘或内存不足｜%s"
            % (_short(exc), manual))
    # 兜底：旧版 ctranslate2 会忽略 copy_files，这里补齐分词模型
    for name in ("source.spm", "target.spm"):
        target = dest / name
        if not target.exists() and (src_dir / name).exists():
            shutil.copyfile(src_dir / name, target)
            log("补齐 %s" % name)
    hashes = {name: sha256_file(dest / name) for name in CT2_FILES if (dest / name).exists()}
    manifest = write_manifest(hashes, dest / info["manifest"])
    still_missing = missing_runtime_files(dest)
    if still_missing:
        raise RuntimeError(
            "转换结束但产物不完整：缺少 %s（%s）。请查看日志或改用离线拷贝：%s"
            % ("、".join(still_missing), dest, manual))
    log("转换完成，CT2 清单：%s" % manifest)
    return {"dir": str(dest), "files": hashes, "manifest": str(manifest),
            "direction": direction}


class Ct2OpusTranslator(Translator):
    """单方向离线翻译器；direction = "en-zh"（默认）或 "zh-en"。"""

    channel = "ct2-opus"
    label = "离线翻译（opus-mt / CT2 int8）"
    online = False

    def __init__(self, root: Optional[Path] = None, beam_size: int = 4,
                 direction: Optional[str] = None) -> None:
        self.direction = normalize_direction(direction)
        self.root = Path(root) if root else model_root(self.direction)
        self.beam_size = beam_size
        self._translator = None
        self._src_sp = None
        self._tgt_sp = None

    @property
    def label(self) -> str:  # type: ignore[override]
        return "离线翻译（%s / CT2 int8）" % model_info(self.direction)["label"]

    def is_ready(self) -> Dict[str, Any]:
        missing = missing_runtime_files(self.root)
        if missing:
            detail = ("未就绪：缺少 %s。请到设置页点「准备离线模型」，或%s"
                      % ("、".join(missing), manual_hint(self.direction)))
        else:
            detail = "就绪"
        return {
            "ready": not missing,
            "detail": detail,
            "channel": self.channel,
            "direction": self.direction,
            "label": self.label,
            "path": str(self.root),
            "missing_files": missing,
            "attribution": model_info(self.direction)["attribution"],
            "license": LICENSE,
        }

    def _ensure(self) -> None:
        if self._translator is not None:
            return
        try:
            import ctranslate2
            import sentencepiece as spm
        except ImportError as exc:
            raise RuntimeError("缺少 ctranslate2/sentencepiece：%s" % exc)
        if not self.is_ready()["ready"]:
            raise RuntimeError(
                "离线翻译模型未就绪（%s %s），请在设置页执行「准备离线模型」"
                % (model_info(self.direction)["label"], self.root))
        self._translator = ctranslate2.Translator(str(self.root), device="cpu",
                                                  compute_type="int8")
        self._src_sp = spm.SentencePieceProcessor(str(self.root / "source.spm"))
        self._tgt_sp = spm.SentencePieceProcessor(str(self.root / "target.spm"))

    def translate_batch(self, texts: List[str]) -> List[str]:
        self._ensure()
        assert self._translator is not None and self._src_sp is not None
        batch = [self._src_sp.encode(t, out_type=str) for t in texts]
        results = self._translator.translate_batch(
            batch, beam_size=self.beam_size, max_batch_size=16,
        )
        out: List[str] = []
        for res in results:
            pieces = res.hypotheses[0]
            out.append(self._tgt_sp.decode(pieces).strip())
        return out

    def release(self) -> None:
        self._translator = None
        self._src_sp = None
        self._tgt_sp = None
