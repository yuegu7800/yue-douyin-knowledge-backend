"""Single-worker extraction jobs shared with the legacy synchronous API."""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

from script.errors import PipelineStageError
from script.observability import reset_request_id, set_request_id
from script.progress import reporting_to

LOGGER = logging.getLogger(__name__)
RETENTION_SECONDS = 7 * 24 * 60 * 60


def _error(code: str, message: str) -> PipelineStageError:
    return PipelineStageError("request", code, message, retryable=True)


class ExtractionJobs:
    """One process owns the service. Persist only the receipt and the filtered result.

    The initial receipt lets a caller distinguish a stopped service from a lost
    reply. Progress remains in memory; a stopped worker must never look live.
    """

    def __init__(self, directory: Path, extraction_lock: threading.Lock):
        self.directory = directory
        self._slot = extraction_lock
        self._lock = threading.Lock()
        self._active: dict | None = None
        self._unsaved: dict | None = None
        self._last_cleanup = None

    def _path(self, job_id: str) -> Path:
        if not isinstance(job_id, str) or not re.fullmatch("[a-f0-9]{32}", job_id):
            raise _error("INVALID_INPUT", "任务编号无效。")
        return self.directory / (job_id + ".json")

    def _write(self, entry: dict) -> None:
        path = self._path(entry["job_id"])
        self.directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as stream:
            tmp = Path(stream.name)
            try:
                stream.write(json.dumps(entry, ensure_ascii=False, allow_nan=False).encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            except BaseException:
                stream.close()
                tmp.unlink(missing_ok=True)
                raise
        try:
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def _cleanup(self) -> None:
        now = time.time()
        if self._last_cleanup is not None and now - self._last_cleanup < 3600:
            return
        self._last_cleanup = now
        try:
            for path in self.directory.glob("*.json"):
                if re.fullmatch("[a-f0-9]{32}", path.stem) and path.stat().st_mtime < now - RETENTION_SECONDS:
                    path.unlink(missing_ok=True)
        except OSError:
            LOGGER.warning("Job receipt cleanup deferred")

    def _read(self, job_id: str) -> dict | None:
        path = self._path(job_id)
        for job in (self._active, self._unsaved):
            if job and job["job_id"] == job_id:
                return job
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (ValueError, OSError) as exc:
            raise _error("JOB_STORAGE_ERROR", "无法读取任务记录，请检查本地服务的磁盘空间。") from exc
        if not isinstance(entry, dict) or entry.get("job_id") != job_id:
            raise _error("JOB_STORAGE_ERROR", "任务记录无效，未导入。")
        if entry.get("state") == "running":
            raise _error("JOB_INTERRUPTED", "提取期间本地服务已停止，请重新提取这条作品。")
        return entry

    @staticmethod
    def _view(entry: dict) -> dict:
        if entry["state"] == "failed":
            return {"success": True, "job_id": entry["job_id"], "state": "failed", "failure": entry["failure"]}
        reply = {k: entry[k] for k in ("job_id", "state", "stage", "progress", "result") if k in entry}
        elapsed = entry.get("finished", time.time()) - entry["started"]
        return {"success": True, **reply, "elapsed_seconds": max(0, int(elapsed))}

    def status(self, job_id: str) -> dict:
        with self._lock:
            entry = self._read(job_id)
            if entry is None:
                raise _error("JOB_NOT_FOUND", "未找到任务，可能已过期或更换了服务。请重新提取这条作品。")
            return self._view(entry)

    def submit(self, job_id: str, signature: str, request_id: str, execute: Callable[[], dict]) -> dict:
        with self._lock:
            prior = self._read(job_id)
            if prior is not None:
                if signature != prior.get("signature"):
                    raise _error("JOB_CONFLICT", "任务编号已用于其他请求。")
                return self._view(prior)
            if not self._slot.acquire(blocking=False):
                raise _error("SERVICE_BUSY", "另一项提取还在运行，完成后请重试。")
            try:
                self._cleanup()
                entry = {
                    "job_id": job_id, "state": "running", "stage": "resolve", "started": time.time(),
                    "signature": signature, "progress": {},
                }
                self._write(entry)
                self._active = entry
                worker = threading.Thread(
                    name="source-scout-extract", target=self._work, args=(entry, request_id, execute),
                    daemon=True,
                )
                worker.start()
                return self._view(entry)
            except BaseException:
                self._active = None
                self._slot.release()
                raise

    def _work(self, entry: dict, request_id: str, execute: Callable[[], dict]) -> None:
        def update(stage: str, progress: dict):
            with self._lock:
                entry.update(stage=stage, progress=progress)

        token = set_request_id(request_id)
        try:
            with reporting_to(update):
                result = execute()
            outcome = {"state": "completed", "stage": "completed", "progress": {}, "result": result}
        except Exception as exc:
            error = exc if isinstance(exc, PipelineStageError) else _error(
                "EXTRACTION_FAILED", "本地提取未完成，请检查服务日志后重试。"
            )
            LOGGER.exception("Background extraction failed", extra={"stage": error.stage, "error_code": error.code})
            failure = error.to_payload(request_id)
            failure.pop("details", None)
            outcome = {"state": "failed", "failure": failure}
        finally:
            reset_request_id(token)
        with self._lock:
            entry.update(outcome, finished=time.time())
            try:
                self._write(entry)
            except (OSError, TypeError, ValueError):
                LOGGER.exception("Could not persist the final receipt, keeping the latest result in memory")
                self._unsaved = entry
            finally:
                self._active = None
                self._slot.release()
