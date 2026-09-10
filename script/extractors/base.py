from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from script.douyin_resolver import DouyinContentMeta


class ExtractorFailure(RuntimeError):
    """Expected failure from one resolver implementation."""

    def __init__(self, message: str, *, code: str = "EXTRACTOR_FAILED") -> None:
        super().__init__(message)
        self.code = code


class DouyinExtractor(Protocol):
    name: str

    def extract(self, share_text: str) -> DouyinContentMeta:
        ...
