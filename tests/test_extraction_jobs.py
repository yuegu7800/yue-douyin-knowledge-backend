from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import web.app as web
from script.errors import PipelineStageError
from script.extraction_jobs import ExtractionJobs, RETENTION_SECONDS
from script.progress import report, reporting_to

START = "/api/video/jobs"
POLL = START + "/status"
LINK = "https://www.douyin.com/video/1234567"
HEADER = {"X-Source-Scout-Job": "1"}
ID = "a" * 32
DATA = {"url": LINK, "job_id": ID, "hotwords": "拍照", "transcript_mode": "auto"}


class JobTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.lock = threading.Lock()
        self.jobs = ExtractionJobs(self.root / ".jobs", self.lock)
        for name, value in [("EXTRACTION_LOCK", self.lock), ("OUTPUT_DIR", self.root), ("JOBS", self.jobs)]:
            change = patch.object(web, name, value)
            change.start()
            self.addCleanup(change.stop)
        self.client = web.app.test_client()
        self.finish = threading.Event()
        self.addCleanup(self._finish)

    def _finish(self):
        self.finish.set()
        self.assertTrue(self.lock.acquire(timeout=6), "worker should release the shared slot")
        self.lock.release()

    def post(self, data=DATA):
        return self.client.post(START, json=data, headers=HEADER)

    def status(self, key=ID):
        return self.client.post(POLL, json={"job_id": key}, headers=HEADER)

    def _sample(self, kind="video"):
        out = self.root / "1234567_测试"
        out.mkdir(exist_ok=True)
        meta = {"aweme_id": "1234567", "title": "拍摄测试", "author": "示例作者",
                "download_url": "https://media.example/private", "content_type": kind, "transcript_source": "asr"}
        (out / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        (out / "transcript.txt").write_text("--- 文案 ---\n拍摄过程\n", encoding="utf-8")
        (out / "transcript_segments.json").write_text(json.dumps({
            "meta": meta, "segments": [{"text": "拍摄过程", "start": 3580.12, "internal": "ignore"}]
        }), encoding="utf-8")
        return out

    def test_submit_is_immediate_coalesced_and_shared_with_legacy_api(self):
        started = threading.Event()

        def run(url, settings):
            self.assertEqual(url, LINK)
            self.assertEqual(settings.hotwords, "拍照")
            self.assertFalse(settings.keep_media)
            report("transcribe", 717.53, 3600.0, "seconds")
            started.set()
            self.assertTrue(self.finish.wait(6))
            return self._sample()

        with patch.object(web, "process_douyin_share", side_effect=run) as proc:
            self.assertTrue(self.client.get("/api/health").json["extraction_jobs"])
            initial = self.post()
            self.assertEqual(initial.status_code, 202)
            self.assertTrue(started.wait(3))
            self.assertEqual(self.post().json["state"], "running")
            self.assertEqual(self.post(dict(DATA, model="tiny")).json["error_code"], "JOB_CONFLICT")
            self.assertEqual(self.post(dict(DATA, job_id="b"*32)).json["error_code"], "SERVICE_BUSY")
            self.assertEqual(self.client.post("/api/video/extract", json=DATA).json["error_code"], "SERVICE_BUSY")
            state = self.status().json
            self.assertEqual(state["stage"], "transcribe")
            self.assertEqual(state["progress"], {"current": 717.53, "total": 3600.0, "unit": "seconds"})
            self.assertNotIn("result", state)
            self._finish()
            result = self.status().json
            self.assertEqual(result["state"], "completed")
            self.assertEqual(result["result"]["video_id"], "1234567")
            self.assertEqual(result["result"]["segments"], [{"start": 3580.12, "text": "拍摄过程"}])
            self.assertEqual(self.post().json, result)
            proc.assert_called_once()
        saved = (self.root / ".jobs" / (ID+".json")).read_text(encoding="utf-8")
        for word in ["download_url", "out_dir", "media.example", "internal", "hotwords"]:
            self.assertNotIn(word, saved)
        self.assertEqual(self.client.get("/files/.jobs/" + ID + ".json").status_code, 404)
        reopened = ExtractionJobs(self.root / ".jobs", threading.Lock())
        self.assertEqual(reopened.status(ID), result)

    def test_legacy_busy_slot_blocks_new_work_and_is_not_a_receipt(self):
        with self.lock:
            self.assertEqual(self.post().json["error_code"], "SERVICE_BUSY")
        self.assertEqual(self.status().status_code, 404)
        self.assertFalse(self.jobs.directory.exists())

    def test_busy_refusals_can_retry_one_id_after_slot_is_released(self):
        with patch.object(web, "process_douyin_share", return_value=self._sample()) as proc:
            with self.lock:
                for _ in range(2):
                    response = self.post()
                    self.assertEqual(response.status_code, 409)
                    self.assertFalse(response.json["success"])
                    self.assertEqual(response.json["error_code"], "SERVICE_BUSY")
                    self.assertEqual(response.json["stage"], "request")
                    self.assertIs(response.json["retryable"], True)
                    self.assertEqual(self.status().json["error_code"], "JOB_NOT_FOUND")
                proc.assert_not_called()
            self.assertEqual(self.post().status_code, 202)
            self._finish()
            done = self.status().json
            self.assertEqual(done["state"], "completed")
            self.assertEqual(self.post().json, done)
            proc.assert_called_once()

    def test_stale_running_receipt_is_not_silently_restarted(self):
        self.jobs.directory.mkdir()
        (self.jobs.directory / (ID+".json")).write_text(
            json.dumps({"state": "running", "job_id": ID}), encoding="utf-8"
        )
        with patch.object(web, "process_douyin_share") as proc:
            self.assertEqual(self.status().json["error_code"], "JOB_INTERRUPTED")
            self.assertEqual(self.post().json["error_code"], "JOB_INTERRUPTED")
            proc.assert_not_called()

    def test_failure_keeps_diagnostic_and_releases_slot(self):
        exc = PipelineStageError("transcribe", "NO_SPEECH", "没有语音", True, {"details": "private"})
        with patch.object(web, "process_douyin_share", side_effect=exc) as proc:
            ack = self.post()
            self._finish()
            body = self.status().json
            self.assertEqual(body["state"], "failed")
            error = body["failure"]
            self.assertEqual(error["request_id"], ack.headers["X-Request-ID"])
            self.assertEqual(error["stage"], "transcribe")
            self.assertTrue(error["retryable"])
            self.assertNotIn("details", error)
            self.assertEqual(self.post().json, body)
            proc.assert_called_once()
        with patch.object(web, "process_douyin_share", return_value=self._sample()):
            self.assertEqual(self.post(dict(DATA, job_id="d"*32)).status_code, 202)
            self._finish()
            self.assertEqual(self.status("d"*32).json["state"], "completed")

    def test_image_result_is_usable_outside_the_request_context(self):
        out = self._sample("image")
        (out/"images").mkdir()
        (out/"images"/"01.jpg").write_bytes(b"example")
        with patch.object(web, "process_douyin_share", return_value=out):
            self.post()
            self._finish()
        result = self.status().json["result"]
        self.assertTrue(result["source_url"].endswith("/note/1234567"))
        with self.client.get(result["images"][0]) as response:
            self.assertEqual(response.data, b"example")

    def test_bad_requests_do_not_create_jobs(self):
        with patch.object(web, "process_douyin_share") as proc:
            for key in ("", None, 3, [], "../", "a"*33):
                self.assertEqual(self.status(key).status_code, 400)
            for props in ({"url":"invalid"}, {"transcript_mode":"unknown"}, {"hotwords":"句"*161}):
                self.assertEqual(self.post(dict(DATA, **props)).status_code, 400)
            for endpoint in (START, POLL):
                for kwargs in ({}, {"headers": dict(HEADER, Origin="https://example.org")},
                               {"headers": HEADER, "environ_base": {"REMOTE_ADDR": "192.0.2.1"}}):
                    self.assertEqual(self.client.post(endpoint, json=DATA, **kwargs).status_code, 400)
            proc.assert_not_called()
        self.assertEqual(self.status().json["error_code"], "JOB_NOT_FOUND")

    def test_cannot_start_without_a_durable_receipt(self):
        with patch.object(self.jobs, "_write", side_effect=OSError("full")), \
                patch.object(web, "process_douyin_share") as proc:
            self.assertEqual(self.post().json["error_code"], "JOB_STORAGE_ERROR")
            proc.assert_not_called()
        self.assertFalse(self.lock.locked())

    def test_cleanup_only_removes_expired_receipts(self):
        self.jobs.directory.mkdir()
        stale = self.jobs.directory / ("b"*32 + ".json")
        keep = self.jobs.directory / "note.json"
        for file in (stale, keep):
            file.write_text("{}", encoding="utf-8")
            os.utime(file, (time.time()-RETENTION_SECONDS-5,)*2)
        with patch.object(web, "process_douyin_share", return_value=self._sample()):
            self.post()
            self._finish()
        self.assertFalse(stale.exists())
        self.assertTrue(keep.exists())
        self.assertEqual(self.status().json["state"], "completed")

    def test_progress_is_scoped_and_unknown_totals_are_not_percentages(self):
        seen = []
        report("before")
        with reporting_to(lambda stage, detail: seen.append((stage, detail))):
            report("ocr", 30, float("nan"), "seconds")
            report("download", 240, 0, "bytes")
            report("audio_extract")
        report("after")
        self.assertEqual(seen, [("ocr", {"current": 30, "unit": "seconds"}),
                                ("download", {"current": 240, "unit": "bytes"}), ("audio_extract", {})])
