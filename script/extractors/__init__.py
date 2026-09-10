from __future__ import annotations

from typing import TYPE_CHECKING

from script.extractors.base import DouyinExtractor

if TYPE_CHECKING:
    from script.extractors.browser import PersistentBrowserExtractor
    from script.extractors.embedded import EmbeddedPageExtractor
    from script.extractors.ytdlp import YtDlpExtractor


def build_default_extractors() -> list[DouyinExtractor]:
    from script.extractors.browser import PersistentBrowserExtractor
    from script.extractors.embedded import EmbeddedPageExtractor
    from script.extractors.ytdlp import YtDlpExtractor

    return [
        EmbeddedPageExtractor(),
        PersistentBrowserExtractor.from_environment(),
        YtDlpExtractor.from_environment(),
    ]


__all__ = [
    "DouyinExtractor",
    "build_default_extractors",
]
