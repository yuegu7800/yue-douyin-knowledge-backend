from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from script.extractors.browser import (
    PersistentBrowserExtractor,
    _find_aweme_item,
    _find_aweme_items,
    _select_target_item,
)


class BrowserExtractorTests(unittest.TestCase):
    def test_finds_detail_api_shape(self) -> None:
        item = {"aweme_id": "123", "video": {}}
        self.assertIs(_find_aweme_item({"data": {"aweme_detail": item}}), item)

    def test_finds_list_api_shape(self) -> None:
        item = {"aweme_id": "456", "images": [{}]}
        self.assertIs(_find_aweme_item({"aweme_list": [item]}), item)

    def test_collects_search_items_and_deduplicates(self) -> None:
        first = {"aweme_id": "123", "video": {}}
        second = {"aweme_id": "456", "images": [{}]}
        payload = {
            "data": [
                {"aweme_info": first},
                {"aweme_info": second},
                {"aweme_info": first},
            ]
        }
        self.assertEqual(_find_aweme_items(payload), [first, second])

    def test_selects_target_instead_of_later_related_item(self) -> None:
        target = {"aweme_id": "123", "video": {}}
        related = {"aweme_id": "999", "video": {}}
        captured = [
            ("https://www.douyin.com/aweme/v1/web/aweme/detail/", target),
            ("https://www.douyin.com/aweme/v1/web/aweme/related/", related),
        ]
        self.assertIs(_select_target_item(captured, "123"), target)

    def test_does_not_fall_back_to_wrong_work(self) -> None:
        related = {"aweme_id": "999", "video": {}}
        captured = [
            ("https://www.douyin.com/aweme/v1/web/aweme/related/", related),
        ]
        self.assertIsNone(_select_target_item(captured, "123"))

    def test_environment_uses_isolated_default_profile(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            extractor = PersistentBrowserExtractor.from_environment()
        self.assertEqual(extractor.profile_dir.name, "douyin")
        self.assertEqual(extractor.profile_dir.parent.name, ".browser-profile")
        self.assertTrue(extractor.headless)

    def test_environment_overrides_profile_and_channel(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            with patch.dict(
                os.environ,
                {
                    "DOUYIN_BROWSER_PROFILE_DIR": root,
                    "DOUYIN_BROWSER_CHANNEL": "msedge",
                    "DOUYIN_BROWSER_HEADLESS": "1",
                },
                clear=True,
            ):
                extractor = PersistentBrowserExtractor.from_environment()
            self.assertEqual(extractor.profile_dir, Path(root))
            self.assertEqual(extractor.channel, "msedge")
            self.assertTrue(extractor.headless)


if __name__ == "__main__":
    unittest.main()
