from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import web.app as web_app
from script.douyin_resolver import DouyinContentMeta
from script.errors import PipelineStageError


class ApiCompatibilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = web_app.app.test_client()

    def test_health_keeps_legacy_fields(self) -> None:
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        for field in ("success", "api_key_configured", "engine", "whisper", "models"):
            self.assertIn(field, response.json)
        self.assertEqual(response.json["service_id"], "yue-douyin-knowledge-backend")
        self.assertIn("checks", response.json)
        self.assertIn("douyin_browser", response.json["checks"])
        self.assertIn("X-Request-ID", response.headers)

    @patch("web.app.resolve_douyin_share")
    def test_video_info_keeps_response_shape(self, resolver) -> None:
        resolver.return_value = DouyinContentMeta(
            aweme_id="123",
            title="title",
            author="author",
            source_url="https://www.douyin.com/video/123",
            download_url="https://media/video.mp4",
        )
        response = self.client.post(
            "/api/video/info",
            json={"url": "https://www.douyin.com/video/123"},
        )
        self.assertEqual(response.status_code, 200)
        for field in ("success", "video_id", "title", "author", "download_url"):
            self.assertIn(field, response.json)

    def test_video_extract_keeps_response_shape(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            output_root = Path(root)
            out_dir = output_root / "123_title"
            out_dir.mkdir()
            (out_dir / "transcript.txt").write_text(
                "标题: title\n\n--- 文案 ---\n\n测试文案\n",
                encoding="utf-8",
            )
            (out_dir / "meta.json").write_text(
                json.dumps(
                    {
                        "aweme_id": "123",
                        "title": "title",
                        "author": "author",
                        "content_type": "video",
                        "download_url": "https://media/video.mp4",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with (
                patch.object(web_app, "OUTPUT_DIR", output_root),
                patch.object(web_app, "process_douyin_share", return_value=out_dir),
            ):
                response = self.client.post(
                    "/api/video/extract",
                    json={"url": "https://www.douyin.com/video/123"},
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["text"], "测试文案")
        for field in (
            "success",
            "video_id",
            "title",
            "author",
            "content_type",
            "download_url",
            "text",
            "out_dir",
            "images",
        ):
            self.assertIn(field, response.json)

    @patch("web.app.PersistentBrowserExtractor.from_environment")
    def test_search_endpoint_shape(self, browser_factory) -> None:
        browser_factory.return_value.discover_search.return_value = [
            DouyinContentMeta(
                aweme_id="789",
                title="search title",
                author="author",
                source_url="https://www.douyin.com/video/789",
                download_url="https://media/video.mp4",
            )
        ]
        response = self.client.post(
            "/api/video/search",
            json={"query": "爱情", "limit": 5},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json["success"])
        self.assertEqual(response.json["items"][0]["video_id"], "789")

    @patch("web.app.PersistentBrowserExtractor.from_environment")
    def test_related_endpoint_shape(self, browser_factory) -> None:
        browser_factory.return_value.discover_related.return_value = []
        response = self.client.post(
            "/api/video/related",
            json={"url": "https://www.douyin.com/video/123", "limit": 5},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["items"], [])

    @patch("web.app.process_douyin_share")
    def test_extract_error_has_stable_code_and_legacy_message(self, process) -> None:
        process.side_effect = PipelineStageError(
            stage="download",
            code="MEDIA_DOWNLOAD_FAILED",
            message="download failed",
            retryable=True,
        )
        response = self.client.post(
            "/api/video/extract",
            json={"url": "https://www.douyin.com/video/123"},
        )
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json["error"], "download failed")
        self.assertEqual(response.json["error_code"], "MEDIA_DOWNLOAD_FAILED")
        self.assertEqual(response.json["stage"], "download")
        self.assertIn("request_id", response.json)

    def test_extract_rejects_unknown_transcript_mode(self) -> None:
        response = self.client.post(
            "/api/video/extract",
            json={
                "url": "https://www.douyin.com/video/123",
                "transcript_mode": "unknown",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json["error_code"], "INVALID_INPUT")


if __name__ == "__main__":
    unittest.main()
