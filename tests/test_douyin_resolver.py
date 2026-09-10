from __future__ import annotations

import unittest

from script.douyin_resolver import (
    DouyinContentMeta,
    DouyinResolveError,
    resolve_douyin_share,
)
from script.extractors.ytdlp import _meta_from_info
from script.extractors.base import ExtractorFailure


class _FailingExtractor:
    name = "failing"

    def extract(self, share_text: str) -> DouyinContentMeta:
        raise RuntimeError("expected failure")


class _SuccessfulExtractor:
    name = "successful"

    def extract(self, share_text: str) -> DouyinContentMeta:
        return DouyinContentMeta(
            aweme_id="123",
            title="title",
            author="author",
            source_url=share_text,
            download_url="https://media/video.mp4",
        )


class _BrowserLoginRequiredExtractor:
    name = "persistent_browser"

    def extract(self, share_text: str) -> DouyinContentMeta:
        raise ExtractorFailure(
            "login required",
            code="DOUYIN_BROWSER_LOGIN_REQUIRED",
        )


class ResolverTests(unittest.TestCase):
    def test_falls_back_to_next_extractor(self) -> None:
        result = resolve_douyin_share(
            "https://www.douyin.com/video/123",
            [_FailingExtractor(), _SuccessfulExtractor()],
        )
        self.assertEqual(result.aweme_id, "123")

    def test_reports_every_failed_extractor(self) -> None:
        with self.assertRaisesRegex(DouyinResolveError, "failing: expected failure"):
            resolve_douyin_share(
                "https://www.douyin.com/video/123",
                [_FailingExtractor()],
            )

    def test_preserves_actionable_browser_error_code(self) -> None:
        with self.assertRaises(DouyinResolveError) as raised:
            resolve_douyin_share(
                "https://www.douyin.com/video/123",
                [_BrowserLoginRequiredExtractor(), _FailingExtractor()],
            )
        self.assertEqual(raised.exception.code, "DOUYIN_BROWSER_LOGIN_REQUIRED")
        self.assertEqual(
            raised.exception.attempts[0]["extractor"],
            "persistent_browser",
        )

    def test_maps_ytdlp_metadata(self) -> None:
        result = _meta_from_info(
            {
                "id": "456",
                "description": "description",
                "uploader": "uploader",
                "url": "https://media/video.mp4",
                "thumbnail": "https://media/cover.jpg",
            },
            "https://www.douyin.com/video/456",
        )
        self.assertEqual(result.aweme_id, "456")
        self.assertEqual(result.download_url, "https://media/video.mp4")
        self.assertEqual(result.cover_url, "https://media/cover.jpg")


if __name__ == "__main__":
    unittest.main()
