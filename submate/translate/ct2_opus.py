"""离线 CT2 通道：Helsinki-NLP/opus-mt-en-zh → CTranslate2 int8。

流程（按需，首次使用执行）：
1. 从 HuggingFace 下载 opus-mt-en-zh（需联网），逐个文件校验 SHA256；
2. 用 ctranslate2 的 TransformersConverter 转成 int8 CT2 模型；
3. 运行时用 sentencepiece 分词 + ct2 Translator 推理，纯本地、无网络。
许可：Helsinki-NLP/opus-mt-en-zh 为 CC-BY-4.0，需保留署名（见 LICENSE-THIRD-PARTY.md）。
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..config import models_dir
from .base import Translator

HF_REPO = "Helsinki-NLP/opus-mt-en-zh"
LICENSE = "CC-BY-4.0"
ATTRIBUTION = "Helsinki-NLP/opus-mt-en-zh (CC-BY-4.0)"
REQUIRED_FILES = ("config.json", "source.spm", "target.spm", "vocab.json")
MANIFEST_NAME = "opus-mt-en-zh.sha256.json"


def model_root() -> Path:
    return Path(os.environ.get("SUBMATE_OPUS_DIR") or (models_dir() / "opus-mt-en-zh-ct2"))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_manifest() -> Dict[str, str]:
    path = model_root() / MANIFEST_NAME
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return {}


def write_manifest(hashes: Dict[str, str]) -> None:
    path = model_root() / MANIFEST_NAME
    path.write_text(json.dumps(hashes, indent=2, sort_keys=True), encoding="utf-8")


def verify_files(root: Optional[Path] = None, expected: Optional[Dict[str, str]] = None
                 ) -> Dict[str, Any]:
    """校验关键文件哈希；未记录哈希时报告 untracked（首次下载后写入）。"""
    root = root or model_root()
    expected = read_manifest() if expected is None else expected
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


def download(dest: Optional[Path] = None, log=print) -> Dict[str, Any]:
    """下载上游模型文件（需要 huggingface_hub 与联网）。"""
    dest = dest or (models_dir() / "opus-mt-en-zh-src")
    dest.mkdir(parents=True, exist_ok=True)
    try:
        from huggingface_hub import snapshot_download
    except ImportError as exc:
        raise RuntimeError(
            "需要 huggingface_hub（pip install huggingface_hub）：%s" % exc)
    log("正在下载 %s → %s" % (HF_REPO, dest))
    snapshot_download(
        repo_id=HF_REPO,
        local_dir=str(dest),
        allow_patterns=["*.json", "*.spm", "*.txt"],
    )
    hashes = {}
    for item in sorted(dest.rglob("*")):
        if item.is_file() and item.name != MANIFEST_NAME:
            hashes[item.name] = sha256_file(item)
    write_manifest(hashes)
    log("下载完成，共 %d 个文件，已记录 SHA256" % len(hashes))
    return {"dir": str(dest), "files": hashes}


def convert(src_dir: Optional[Path] = None, dest: Optional[Path] = None, log=print
            ) -> Dict[str, Any]:
    """把上游模型转成 CT2 int8。"""
    src_dir = src_dir or (models_dir() / "opus-mt-en-zh-src")
    dest = dest or model_root()
    try:
        import ctranslate2
    except ImportError as exc:
        raise RuntimeError("需要 ctranslate2：%s" % exc)
    if not (src_dir / "config.json").exists():
        raise RuntimeError("源模型目录不完整：%s" % src_dir)
    dest.mkdir(parents=True, exist_ok=True)
    log("正在转换 %s → %s（int8）" % (src_dir, dest))
    converter = ctranslate2.converters.TransformersConverter(str(src_dir))
    converter.convert(str(dest), quantization="int8", force=True)
    log("转换完成")
    return {"dir": str(dest)}


class Ct2OpusTranslator(Translator):
    channel = "ct2-opus"
    label = "离线翻译（opus-mt-en-zh / CT2 int8）"
    online = False

    def __init__(self, root: Optional[Path] = None, beam_size: int = 4) -> None:
        self.root = Path(root) if root else model_root()
        self.beam_size = beam_size
        self._translator = None
        self._src_sp = None
        self._tgt_sp = None

    def is_ready(self) -> Dict[str, Any]:
        missing = [n for n in ("model.bin", "source.spm", "target.spm", "shared_vocabulary.json")
                   if not (self.root / n).exists()]
        detail = "未转换：缺少 %s" % ", ".join(missing) if missing else "就绪"
        return {
            "ready": not missing,
            "detail": detail,
            "channel": self.channel,
            "path": str(self.root),
            "attribution": ATTRIBUTION,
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
                "离线翻译模型未就绪（%s），请在设置页执行「下载并转换」" % self.root)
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
