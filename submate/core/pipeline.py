"""任务管线：单工作线程串行执行转写/翻译/模型准备，支持进度、取消、失败回显。"""
from __future__ import annotations

import os
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import db
from ..config import ASR_MODELS, MEDIA_EXTS
from . import audio, textseg
from .asr import (
    AsrError, CancelToken, Cancelled, FakeEngine, make_engine,
    missing_model_error, resolve_model,
)

PROGRESS_FLUSH_INTERVAL = 0.4


class ProgressReporter:
    """进度上报：单调递增 + 节流写库。"""

    def __init__(self, job_id: int) -> None:
        self.job_id = job_id
        self.value = 0.0
        self.last_flush = 0.0
        self.message = ""

    def set(self, value: float, message: Optional[str] = None, force: bool = False) -> None:
        value = max(self.value, min(max(value, 0.0), 1.0))
        changed = value - self.value > 1e-6
        self.value = value
        if message is not None:
            self.message = message
        now = time.time()
        if force or now - self.last_flush >= PROGRESS_FLUSH_INTERVAL:
            self.last_flush = now
            fields: Dict[str, Any] = {"progress": round(self.value, 4)}
            if self.message:
                fields["message"] = self.message
            if changed or message:
                db.update_job(self.job_id, **fields)

    def fail(self, error: str) -> None:
        db.update_job(self.job_id, status="failed", error=error,
                      message=error, finished_at=time.time())


class JobManager:
    """进程内单例：一个工作线程按入队顺序执行任务。"""

    _instance: Optional["JobManager"] = None
    _instance_lock = threading.Lock()

    def __init__(self, engine_factory: Optional[Callable[..., Any]] = None) -> None:
        self.engine_factory = engine_factory or make_engine
        self._tokens: Dict[int, CancelToken] = {}
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._running_job: Optional[int] = None
        self.engine = None
        self.engine_key: Optional[str] = None
        self._lock = threading.RLock()

    # -------------------------------------------------------------- 生命周期
    @classmethod
    def instance(cls) -> "JobManager":
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="submate-worker",
                                            daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread:
            thread.join(timeout=timeout)

    def _loop(self) -> None:
        while not self._stop.is_set():
            job = self._next_queued()
            if job is None:
                self._wake.wait(0.2)
                self._wake.clear()
                continue
            self._execute(job)

    def _next_queued(self) -> Optional[Dict[str, Any]]:
        row = db.get_conn().execute(
            "SELECT id FROM jobs WHERE status='queued' ORDER BY id ASC LIMIT 1"
        ).fetchone()
        return db.get_job(int(row["id"])) if row else None

    # -------------------------------------------------------------- 入队/取消
    def submit(self, kind: str, project_id: Optional[int],
               params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        job = db.create_job(kind, project_id, params or {})
        self._tokens[job["id"]] = CancelToken()
        self._wake.set()
        return job

    def cancel(self, job_id: int) -> Dict[str, Any]:
        token = self._tokens.get(job_id)
        job = db.get_job(job_id)
        if job is None:
            return {"ok": False, "error": "任务不存在"}
        if job["status"] == "queued":
            db.update_job(job_id, status="cancelled", message="已取消（排队中）",
                          finished_at=time.time())
            return {"ok": True, "status": "cancelled", "immediate": True}
        if job["status"] == "running":
            if token:
                token.cancel()
            db.update_job(job_id, message="正在取消…")
            return {"ok": True, "status": "cancelling", "immediate": False}
        return {"ok": True, "status": job["status"], "immediate": True}

    def cancel_all(self, kind: Optional[str] = None) -> int:
        count = 0
        for job in db.list_jobs(limit=200):
            if job["status"] not in ("queued", "running"):
                continue
            if kind and job["kind"] != kind:
                continue
            self.cancel(job["id"])
            count += 1
        return count

    def retry(self, job_id: int) -> Dict[str, Any]:
        old = db.get_job(job_id)
        if old is None:
            raise ValueError("任务不存在")
        if old["status"] in ("queued", "running"):
            raise ValueError("任务尚未结束")
        return self.submit(old["kind"], old["project_id"], old["params"])

    # -------------------------------------------------------------- 执行
    def _execute(self, job: Dict[str, Any]) -> None:
        job_id = job["id"]
        token = self._tokens.setdefault(job_id, CancelToken())
        self._running_job = job_id
        reporter = ProgressReporter(job_id)
        db.update_job(job_id, status="running", started_at=time.time(),
                      progress=0.0, message="开始执行")
        project_id = job["project_id"]
        try:
            if job["kind"] == "transcribe":
                self._run_transcribe(job, reporter, token)
            elif job["kind"] == "translate":
                self._run_translate(job, reporter, token)
            elif job["kind"] == "model-setup":
                self._run_model_setup(job, reporter, token)
            else:
                raise ValueError("未知任务类型：%s" % job["kind"])
        except Cancelled:
            db.update_job(job_id, status="cancelled", message="已取消",
                          finished_at=time.time())
            # 取消时立刻释放模型内存（要求 3 秒内完成）
            self.release_engine()
            if project_id:
                project = db.get_project(project_id)
                if project and project["status"] in ("transcribing", "translating"):
                    db.update_project(project_id, status="cancelled")
        except Exception as exc:
            message = str(exc) or exc.__class__.__name__
            reporter.fail(message)
            traceback.print_exc()
            if project_id:
                project = db.get_project(project_id)
                if project:
                    db.update_project(project_id, status="failed", error=message)
        else:
            db.update_job(job_id, status="done", progress=1.0,
                          message="完成", finished_at=time.time())
        finally:
            self._running_job = None
            self._tokens.pop(job_id, None)

    # -------------------------------------------------------------- 转写
    def _engine_for(self, model_size: str):
        key = model_size
        if self.engine is not None and self.engine_key == key:
            return self.engine
        if self.engine is not None:
            self.engine.release()
        self.engine = self.engine_factory(model_size=model_size)
        self.engine_key = key
        return self.engine

    def release_engine(self) -> None:
        if self.engine is not None:
            try:
                self.engine.release()
            finally:
                self.engine = None
                self.engine_key = None

    def _run_transcribe(self, job: Dict[str, Any], reporter: ProgressReporter,
                        token: CancelToken) -> None:
        params = job["params"] or {}
        project_id = job["project_id"]
        project = db.get_project(project_id)
        if project is None:
            raise ValueError("项目不存在")
        cfg = db.get_settings()
        source_lang = str(params.get("source_lang") or project.get("source_lang")
                          or cfg.get("source_lang") or "en").lower()
        cjk = source_lang in ("zh", "zh-cn", "cmn", "chinese")
        model_size = resolve_model(source_lang, params.get("model_size")
                                   or cfg.get("asr_model") or "base.en")
        language = "zh" if cjk else (params.get("language") or cfg.get("language") or "en")
        duration = float(project["duration"] or 0)
        if duration <= 0:
            duration = audio.probe_duration(project["media_path"])
            db.update_project(project_id, duration=duration)
        db.update_project(project_id, status="transcribing", error=None,
                          asr_model=model_size, language=language,
                          source_lang=source_lang)
        reporter.set(0.02, "解码音频", force=True)

        wav_path = None
        try:
            wav_path = audio.decode_to_wav(
                project["media_path"], cancel_check=token.raise_if_cancelled)
            token.raise_if_cancelled()
            reporter.set(0.06, "加载模型 %s" % model_size, force=True)
            engine = self._engine_for(model_size)
            if hasattr(engine, "is_ready") and not engine.is_ready():
                raise AsrError(missing_model_error(model_size, source_lang))
            asr_segments: List[Dict[str, Any]] = []
            last_progress = 0.06
            for seg in engine.transcribe(wav_path, language=language, tokens=token,
                                         task="transcribe"):
                token.raise_if_cancelled()
                asr_segments.append(seg)
                end = float(seg.get("end") or 0)
                ratio = min(1.0, end / duration) if duration > 0 else 0.0
                value = 0.06 + ratio * 0.86
                if value > last_progress:
                    last_progress = value
                    reporter.set(value, "转写中 %d 段 · %.0f%%" % (
                        len(asr_segments), ratio * 100))
            token.raise_if_cancelled()
            if not asr_segments:
                raise AsrError("未识别到语音内容（可能为纯音乐或静音）")
            reporter.set(0.93, "断句与排版", force=True)
            cues = textseg.segments_from_asr(
                asr_segments, duration,
                lang=source_lang,
                max_chars=int(cfg.get("max_chars_per_line", 42)),
                max_lines=int(cfg.get("max_lines", 2)),
                max_cps=float(cfg.get("max_cps", 20)),
                pause_threshold=float(cfg.get("pause_threshold", 0.45)),
            )
            if not cues:
                raise AsrError("断句结果为空，请检查音频内容")
            token.raise_if_cancelled()
            count = db.replace_segments(project_id, cues, source="asr")
            db.update_project(project_id, status="ready", error=None,
                              language=language, source_lang=source_lang,
                              asr_model=model_size)
            db.update_job(job["id"], result={
                "segments": count, "asr_segments": len(asr_segments),
                "duration": round(duration, 3), "model": model_size,
                "language": language, "source_lang": source_lang,
                "engine": getattr(engine, "name", "unknown"),
            })
            reporter.set(1.0, "完成：%d 条字幕" % count, force=True)
        finally:
            if wav_path:
                try:
                    os.unlink(wav_path)
                except OSError:
                    pass

    # -------------------------------------------------------------- 翻译
    def _run_translate(self, job: Dict[str, Any], reporter: ProgressReporter,
                       token: CancelToken) -> None:
        from .. import translate as translate_pkg
        params = job["params"] or {}
        project_id = job["project_id"]
        project = db.get_project(project_id)
        if project is None:
            raise ValueError("项目不存在")
        cfg = db.get_settings()
        channel = params.get("channel") or cfg.get("translate_channel") or "none"
        segments = db.list_segments(project_id)
        if not segments:
            raise ValueError("项目还没有字幕，请先转写")
        source_lang = str(project.get("source_lang") or "en").lower()
        direction = translate_pkg.direction_for(source_lang)
        db.update_project(project_id, status="translating", error=None)
        translator = translate_pkg.get_translator(channel, cfg, direction=direction)
        status = translator.is_ready()
        if not status.get("ready"):
            raise ValueError("翻译通道不可用（%s）：%s" % (direction, status.get("detail")))
        reporter.set(0.02, "翻译通道 %s · %s" % (channel, direction), force=True)
        entries = db.list_glossary()
        result = translate_pkg.translate_segments(
            segments, translator, entries,
            progress=lambda value, msg: reporter.set(0.05 + value * 0.9, msg),
            cancel_check=token.raise_if_cancelled,
            source_lang=source_lang,
        )
        token.raise_if_cancelled()
        updates = []
        for i, seg in enumerate(segments):
            item = dict(seg)
            item["translation"] = result["translations"].get(i, "")
            updates.append(item)
        db.bulk_set_segments(project_id, updates)
        db.update_project(project_id, status="ready", error=None)
        db.update_job(job["id"], result={
            "channel": channel, "direction": direction,
            "source_lang": source_lang, "target_lang": result["target_lang"],
            "groups": result["groups"],
            "translated": result["translated"], "low_quality": result["low_quality"],
        })
        reporter.set(1.0, "完成：%d 个句群" % result["groups"], force=True)

    # -------------------------------------------------------------- 模型准备
    def _run_model_setup(self, job: Dict[str, Any], reporter: ProgressReporter,
                         token: CancelToken) -> None:
        from ..translate import ct2_opus
        params = job["params"] or {}
        step = params.get("step", "all")
        direction = ct2_opus.normalize_direction(params.get("direction"))
        info = ct2_opus.model_info(direction)
        reporter.set(0.02, "准备离线翻译模型（%s）" % info["label"], force=True)
        missing = ct2_opus.missing_deps(step)
        if missing:
            raise RuntimeError(
                "缺少依赖：%s。请运行 %s，或%s"
                % ("、".join(missing), ct2_opus.INSTALL_HINT,
                   ct2_opus.manual_hint(direction)))
        logs: List[str] = []
        if step in ("download", "all"):
            token.raise_if_cancelled()
            reporter.set(0.1, "下载 %s（约 300 MB）" % info["repo"])
            ct2_opus.download(log=logs.append, direction=direction)
        if step in ("convert", "all"):
            token.raise_if_cancelled()
            reporter.set(0.6, "转换为 CT2 int8")
            ct2_opus.convert(log=logs.append, direction=direction)
        token.raise_if_cancelled()
        reporter.set(0.95, "校验 CT2 产物")
        report = ct2_opus.verify_files(direction=direction)
        if not report["ok"]:
            raise RuntimeError(
                "模型校验未通过：缺少 %s；哈希不匹配 %s。%s"
                % ("、".join(report["missing"]) or "无",
                   "、".join(m["name"] for m in report["mismatch"]) or "无",
                   ct2_opus.manual_hint(direction)))
        db.update_job(job["id"], result={
            "logs": logs[-20:], "ready": True, "direction": direction, "verify": {
                "ok": report["ok"], "missing": report["missing"],
                "mismatch": report["mismatch"], "untracked": report["untracked"],
            },
        })
        reporter.set(1.0, "模型就绪", force=True)


# ------------------------------------------------------------------ 批量

def create_project_from_path(path: str, name: Optional[str] = None,
                             asr_model: str = "base.en",
                             source_lang: str = "en") -> Dict[str, Any]:
    """登记媒体文件（本地绝对路径，不走 HTTP 上传）。"""
    p = Path(path).expanduser()
    if not p.exists():
        raise FileNotFoundError("文件不存在：%s" % path)
    if p.suffix.lower() not in MEDIA_EXTS:
        raise ValueError("不支持的媒体格式：%s" % p.suffix)
    lang = "zh" if str(source_lang).lower() in ("zh", "zh-cn", "cmn", "chinese") else "en"
    duration = audio.probe_duration(str(p))
    base = name or p.stem
    final_name = db.unique_project_name(base)
    return db.create_project(final_name, str(p.resolve()), duration,
                             language=lang, asr_model=asr_model,
                             source_lang=lang)


def submit_batch(paths: List[str], model_size: str = "base.en",
                 language: str = "en", source_lang: str = "en",
                 manager: Optional[JobManager] = None
                 ) -> Dict[str, Any]:
    """批量入队：每个文件一个项目一个任务，串行执行，失败不阻塞后续。"""
    manager = manager or JobManager.instance()
    batch_id = uuid.uuid4().hex[:12]
    items: List[Dict[str, Any]] = []
    for raw in paths:
        path = (raw or "").strip().strip('"')
        if not path:
            continue
        try:
            project = create_project_from_path(path, asr_model=model_size,
                                               source_lang=source_lang)
        except Exception as exc:
            job = db.create_job("transcribe", None, {
                "path": path, "batch_id": batch_id, "model_size": model_size,
                "language": language, "source_lang": source_lang,
            })
            db.update_job(job["id"], status="failed", error=str(exc),
                          message=str(exc), finished_at=time.time())
            items.append({"job_id": job["id"], "project_id": None, "path": path,
                          "status": "failed", "error": str(exc)})
            continue
        job = manager.submit("transcribe", project["id"], {
            "batch_id": batch_id, "model_size": model_size, "language": language,
            "source_lang": source_lang,
        })
        items.append({"job_id": job["id"], "project_id": project["id"],
                      "path": project["media_path"], "name": project["name"],
                      "status": "queued", "error": None})
    return {"batch_id": batch_id, "items": items}


def batch_state(batch_id: Optional[str] = None) -> Dict[str, Any]:
    rows = db.list_jobs(limit=200)
    items = []
    for job in rows:
        params = job["params"] or {}
        if batch_id and params.get("batch_id") != batch_id:
            continue
        project = db.get_project(job["project_id"]) if job["project_id"] else None
        items.append({
            "job_id": job["id"], "project_id": job["project_id"],
            "kind": job["kind"], "status": job["status"],
            "progress": job["progress"], "message": job["message"],
            "error": job["error"], "params": params,
            "name": project["name"] if project else Path(params.get("path") or "").name,
            "media_path": project["media_path"] if project else params.get("path"),
            "duration": project["duration"] if project else 0,
        })
    return {"items": items, "batch_id": batch_id}
