from __future__ import annotations

import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

from script.config import Settings
from script.crosscheck import crosscheck
from script.douyin_resolver import DouyinContentMeta, DouyinResolveError, expand_share_url
from script.downloader import download_file
from script.extractors.base import ExtractorFailure
from script.extractors.browser import _require_accessible_page
from script.ocr_extractor import OCRLine, OCRResult
from script.pipeline import _process_video
from script.transcriber import TranscriptResult
import web.app as web


class ComparisonTests(unittest.TestCase):
    def test_optional_local_vocabulary_reaches_only_the_pipeline(self):
        with tempfile.TemporaryDirectory() as root, patch.object(web, "OUTPUT_DIR", Path(root)), \
                patch.object(web, "process_douyin_share", return_value=Path(root)) as process:
            client = web.app.test_client()
            url = "https://www.douyin.com/video/123"
            for value in [123, ["more"], "字" * 161]:
                invalid = client.post("/api/video/extract", json={"url": url, "hotwords": value})
                self.assertEqual(invalid.status_code, 400)
            process.assert_not_called()
            valid = client.post("/api/video/extract", json={"url": url, "hotwords": "海马体，工作记忆"})
            self.assertEqual(valid.status_code, 200)
            self.assertEqual(process.call_args.kwargs["settings"].hotwords, "海马体，工作记忆")
            self.assertNotIn("hotwords", valid.get_json())

    def test_api_only_lists_current_pages_in_source_order(self):
        with tempfile.TemporaryDirectory() as root, patch.object(web, "OUTPUT_DIR", Path(root)):
            out_dir = Path(root) / "item"
            images = out_dir / "images"
            images.mkdir(parents=True)
            for filename in ("01.jpg", "02.jpg", "02.png", "100.webp", "unrelated.jpg"):
                (images / filename).write_bytes(b"sample")
            meta = {"source_details": {"image_files": ["01.jpg", "02.png", "100.webp"]}}
            with web.app.test_request_context("/"):
                response = web._list_images(out_dir, meta)
            self.assertEqual([name.split("/")[-1] for name in response], meta["source_details"]["image_files"])

    def setUp(self):
        self.captions = [
            {"start": 0.0, "text": "月光照在海面上"},
            {"start": 4.5, "text": "请把这句话写进日记"},
            {"start": 8.0, "text": "明天一起去看日出"},
        ]
        self.voice = [
            {"start": 0.0, "end": 7.0, "text": "月光，照在海面上。请把这句话写进笔记！"},
            {"start": 8.2, "end": 11, "text": "明天，一起去看日出。"},
        ]
        self.meta = DouyinContentMeta("123", "样例", "作者", "https://www.douyin.com/video/123", download_url="media")

    def test_recognizes_a_local_substitution_across_different_line_breaks(self):
        review = crosscheck(self.captions, self.voice)
        self.assertEqual(review["compared"], 3)
        self.assertEqual(review["differences"], [
            {"start": 4.5, "caption": "请把这句话写进日记", "spoken": "请把这句话写进笔记"},
        ])

    def test_never_claims_a_match_when_unrelated_or_one_track_is_missing(self):
        self.assertEqual(crosscheck([], self.voice)["status"], "no_captions")
        self.assertEqual(crosscheck(self.captions, [])["status"], "no_speech")
        far = [dict(start=70, end=80, text="月光照在海面上")]
        other = [dict(start=0, end=10, text="完全无关的测试文字")]
        for lines in [far, other]:
            result = crosscheck(self.captions, lines)
            self.assertEqual(result["status"], "not_aligned")
            self.assertEqual(result["differences"], [])

    def process(self, directory, *, mode="compare", captions=True, speech=True):
        rows = [OCRLine(i["start"], i["text"], 0.97) for i in self.captions] if captions else []
        ocr = OCRResult("\n".join(r.text for r in rows), rows, 30, 3, 1)
        asr = TranscriptResult("\n".join(row["text"] for row in self.voice), self.voice)
        with (
            patch("script.pipeline.download_file", side_effect=lambda url, dest: dest.write_bytes(b"media")) as get,
            patch("script.pipeline.extract_audio", side_effect=lambda src, dest, **kw: dest.write_bytes(b"wav")),
            patch("script.pipeline.extract_video_subtitles", return_value=ocr),
            patch("script.pipeline.transcribe_audio", return_value=asr, side_effect=None if speech else RuntimeError("test")) as model,
        ):
            _process_video(self.meta, directory, Settings(output_dir=directory, transcription_mode=mode))
        self.assertFalse(list(directory.glob(".media-*")))
        self.assertEqual(get.call_count, 1)
        if mode == "auto":
            model.assert_not_called()
        return json.loads((directory / "meta.json").read_text(encoding="utf-8"))

    def test_compare_keeps_original_text_and_cleans_temporary_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            meta = self.process(folder)
            self.assertEqual(meta["transcript_source"], "video_ocr")
            self.assertEqual(meta["source_details"]["review"]["compared"], 3)
            self.assertIn("日记", (folder / "transcript.txt").read_text(encoding="utf-8"))
            self.assertIn("笔记", (folder / "transcript_asr.txt").read_text(encoding="utf-8"))
            self.assertFalse((folder / "video.mp4").exists())
            self.assertFalse((folder / "audio.wav").exists())

    def test_optional_speech_failure_and_missing_captions_keep_the_working_track(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = self.process(Path(tmp), speech=False)
            self.assertEqual(meta["source_details"]["review"]["status"], "asr_failed")
            meta = self.process(Path(tmp), captions=False)
            self.assertEqual(meta["source_details"]["review"]["status"], "no_captions")
            self.assertEqual(meta["transcript_source"], "asr")

    def test_auto_keeps_fast_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = self.process(Path(tmp), mode="auto")
            self.assertNotIn("review", meta["source_details"])

    def test_api_exposes_only_renderable_segments_and_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "notes"
            folder.mkdir()
            meta = self.process(folder)
            with (
                patch.object(web, "OUTPUT_DIR", root),
                patch.object(web, "process_douyin_share", return_value=folder) as process,
            ):
                res = web.app.test_client().post("/api/video/extract",
                    json={"url": "https://v.douyin.com/abc/", "transcript_mode": "compare"})
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.json["source_url"], self.meta.source_url)
                self.assertEqual(res.json["review"], meta["source_details"]["review"])
                self.assertEqual(len(res.json["segments"]), 3)
                self.assertNotIn("meta", res.json["segments"][0])
                self.assertEqual(process.call_args.kwargs["settings"].transcription_mode, "compare")


class RequestTests(unittest.TestCase):
    def test_punctuation_and_modal_links(self):
        self.assertEqual(expand_share_url("复制【https://v.douyin.com/abc/】后打开"), "https://v.douyin.com/abc/")
        self.assertEqual(expand_share_url("https://www.douyin.com/?modal_id=123"), "https://www.douyin.com/video/123")
        for value in ("https://douyin.com.example.com/a", "https://www.douyin.com@other.example/a", "https://example.com"):
            with self.assertRaises(DouyinResolveError):
                expand_share_url(value)

    def test_unexpected_request_shapes_have_readable_400s(self):
        with web.app.test_client() as client:
            for route in ("info", "extract", "search", "related"):
                for payload in ([{"url":"abc"}], {"url":7, "query": 2}, {}):
                    with self.subTest(route=route, payload=payload):
                        response = client.post("/api/video/" + route, json=payload)
                        self.assertEqual(response.status_code, 400)
                        self.assertEqual(response.json["error_code"], "INVALID_INPUT")
                        self.assertIn("request_id", response.json)

    def test_service_busy_is_recoverable(self):
        with web.EXTRACTION_LOCK:
            res = web.app.test_client().post("/api/video/extract", json={"url":"https://www.douyin.com/video/123"})
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json["error_code"], "SERVICE_BUSY")
        self.assertTrue(res.json["retryable"])

    def test_access_prompts_are_never_reported_as_an_empty_list(self):
        _require_accessible_page("搜索结果", "继续搜索")
        for title, text, code in [
            ("验证码中间页", "", "DOUYIN_VERIFICATION_REQUIRED"),
            ("", "请登录后搜索", "DOUYIN_BROWSER_LOGIN_REQUIRED"),
        ]:
            with self.assertRaises(ExtractorFailure) as failure:
                _require_accessible_page(title, text)
            self.assertEqual(failure.exception.code, code)
            with patch.object(web.PersistentBrowserExtractor, "discover_search", side_effect=failure.exception):
                response = web.app.test_client().post("/api/video/search", json={"query":"写作练习"})
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json["error_code"], code)

    def test_failed_download_does_not_pollute_cache_or_replace_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.jpg"
            path.write_bytes(b"prior")
            response = MagicMock()
            response.__enter__.return_value = response
            response.headers = {"Content-Type":"image/jpeg"}

            def stream(**kwargs):
                yield b"partial"
                raise OSError("network interrupted")

            response.iter_content.side_effect = stream
            with patch("script.downloader.requests.get", return_value=response):
                with self.assertRaises(OSError):
                    download_file("https://example.com/fake", path)
                self.assertEqual(path.read_bytes(), b"prior")
                self.assertFalse(list(Path(tmp).glob("*.part")))
                response.headers = {"Content-Type":"text/html"}
                with self.assertRaises(ValueError):
                    download_file("https://example.com/fake", path)
                self.assertEqual(path.read_bytes(), b"prior")
