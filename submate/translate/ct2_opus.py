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
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..config import models_dir
from .base import Translator

HF_REPO = "Helsinki-NLP/opus-mt-en-zh"
LICENSE = "CC-BY-4.0"
ATTRIBUTION = "Helsinki-NLP/opus-mt-en-zh (CC-BY-4.0)"

# 转换产物（在 CT2 目录里）；is_ready 依赖 model.bin 与两个 spm、共享词表
CT2_FILES = ("model.bin", "config.json", "shared_vocabulary.json", "source.spm", "target.spm")
REQUIRED_FILES = CT2_FILES

# 两份清单用途不同，不要混用：
#   MANIFEST_NAME           记录 CT2 产物自身的哈希（转换后写入 CT2 目录，用于自检）
#   UPSTREAM_MANIFEST_NAME  记录上游下载文件的哈希（写入下载暂存目录，用于核对下载内容）
MANIFEST_NAME = "opus-mt-en-zh.sha256.json"
UPSTREAM_MANIFEST_NAME = "opus-mt-en-zh-upstream.sha256.json"

# 上游权重文件名（TransformersConverter 必需）；两种格式任一存在即可
WEIGHT_PATTERNS = ("pytorch_model.bin", "model.safetensors")
ALLOW_PATTERNS = ["*.json", "*.spm", "*.txt", "*.bin", "*.safetensors"]


def model_root() -> Path:
    return Path(os.environ.get("SUBMATE_OPUS_DIR") or (models_dir() / "opus-mt-en-zh-ct2"))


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


def verify_files(root: Optional[Path] = None, expected: Optional[Dict[str, str]] = None
                 ) -> Dict[str, Any]:
    """校验 CT2 产物（对照 CT2 目录里的产物清单，而不是上游清单）。"""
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
        allow_patterns=list(ALLOW_PATTERNS),
    )
    hashes = {}
    for item in sorted(dest.rglob("*")):
        if item.is_file() and item.name not in (MANIFEST_NAME, UPSTREAM_MANIFEST_NAME):
            hashes[item.name] = sha256_file(item)
    manifest = write_manifest(hashes, dest / UPSTREAM_MANIFEST_NAME)
    if not any(name in hashes for name in WEIGHT_PATTERNS):
        raise RuntimeError(
            "下载结果里没有权重文件（%s），无法转换；请检查网络或上游仓库：%s"
            % (" / ".join(WEIGHT_PATTERNS), dest))
    log("下载完成，共 %d 个文件，上游清单：%s" % (len(hashes), manifest))
    return {"dir": str(dest), "files": hashes, "manifest": str(manifest)}


def convert(src_dir: Optional[Path] = None, dest: Optional[Path] = None, log=print
            ) -> Dict[str, Any]:
    """把上游模型转成 CT2 int8，并写入 CT2 产物哈希清单。"""
    src_dir = src_dir or (models_dir() / "opus-mt-en-zh-src")
    dest = dest or model_root()
    try:
        import ctranslate2
    except ImportError as exc:
        raise RuntimeError("需要 ctranslate2：%s" % exc)
    if not (src_dir / "config.json").exists():
        raise RuntimeError("源模型目录不完整：%s" % src_dir)
    if not any((src_dir / name).exists() for name in WEIGHT_PATTERNS):
        raise RuntimeError(
            "源模型目录缺少权重文件（%s），请重新下载：%s"
            % (" / ".join(WEIGHT_PATTERNS), src_dir))
    dest.mkdir(parents=True, exist_ok=True)
    log("正在转换 %s → %s（int8）" % (src_dir, dest))
    converter = ctranslate2.converters.TransformersConverter(
        str(src_dir), copy_files=["source.spm", "target.spm"])
    converter.convert(str(dest), quantization="int8", force=True)
    # 兜底：旧版 ctranslate2 会忽略 copy_files，这里补齐分词模型
    for name in ("source.spm", "target.spm"):
        target = dest / name
        if not target.exists() and (src_dir / name).exists():
            shutil.copyfile(src_dir / name, target)
            log("补齐 %s" % name)
    hashes = {name: sha256_file(dest / name) for name in CT2_FILES if (dest / name).exists()}
    manifest = write_manifest(hashes, dest / MANIFEST_NAME)
    log("转换完成，CT2 清单：%s" % manifest)
    return {"dir": str(dest), "files": hashes, "manifest": str(manifest)}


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
