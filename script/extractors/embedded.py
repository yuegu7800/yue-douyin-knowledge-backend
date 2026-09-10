from __future__ import annotations

from script.douyin_resolver import (
    DouyinContentMeta,
    expand_share_url,
    normalize_to_share_page,
    parse_share_page_html,
    resolve_share_page,
    _session,
)
from script.extractors.base import ExtractorFailure


class EmbeddedPageExtractor:
    """Extract metadata from SSR data embedded in the public share page."""

    name = "embedded_page"

    def extract(self, share_text: str) -> DouyinContentMeta:
        session = _session()
        share_url = expand_share_url(share_text)
        fetch_url = normalize_to_share_page(share_url)
        page_url, html = resolve_share_page(session, fetch_url)
        try:
            return parse_share_page_html(html, page_url, share_url)
        except Exception as exc:
            raise ExtractorFailure(
                str(exc),
                code="DOUYIN_EMBEDDED_DATA_MISSING",
            ) from exc
