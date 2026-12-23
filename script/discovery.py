"""Search cards only need enough metadata to identify a public work.

Do not resolve media or download anything until a user chooses a candidate.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urlsplit

from script.douyin_resolver import IMAGE_AWEME_TYPES, DouyinContentMeta


def text(value: Any, size: int = 500) -> str:
    return " ".join(value.split())[:size] if isinstance(value, str) else ""


def public_work_id(value: Any) -> str:
    candidate = str(value)
    return candidate if re.fullmatch(r"[1-9][0-9]{0,29}", candidate) else ""


def artwork(value: Any) -> str | None:
    if isinstance(value, dict):
        value = value.get("url_list", value.get("urlList"))
    if not isinstance(value, list):
        return None
    return next((v for v in value if isinstance(v, str) and v.startswith("https://") and len(v) <= 4096), None)


def candidate(item: dict[str, Any]) -> DouyinContentMeta | None:
    """A listing may omit play_addr, a video manifest or the original images."""
    work_id = public_work_id(item.get("aweme_id") or item.get("awemeId"))
    if not work_id or item.get("is_ads") or item.get("aweme_type") == 101:
        return None
    title = text(item.get("desc")) or text(item.get("caption")) or text(item.get("title"))
    if not title and "images" not in item and "video" not in item:
        return None
    author_info = item.get("author")
    author = ""
    if isinstance(author_info, dict):
        author = text(author_info.get("nickname"), 120) or text(author_info.get("unique_id"), 120)
    video = item.get("video")
    video = video if isinstance(video, dict) else {}
    images = item.get("images")
    images = images if isinstance(images, list) else []
    kind = item.get("aweme_type")
    image = (isinstance(kind, int) and kind in IMAGE_AWEME_TYPES) or bool(images)
    path = "note" if image else "video"
    cover = artwork(images[0]) if images else None
    cover = cover or artwork(video.get("cover")) or artwork(video.get("origin_cover"))
    duration = video.get("duration") or item.get("duration")
    seconds = None
    if not image and type(duration) in (int, float) and 0 < duration <= 86_400_000:
        seconds = max(1, round(duration / 1000))
    return DouyinContentMeta(
        aweme_id=work_id, title=title or f"抖音作品 {work_id}", author=author,
        content_type="image" if image else "video",
        source_url=f"https://www.douyin.com/{path}/{work_id}",
        cover_url=cover, duration_seconds=seconds,
    )


def visible_candidate(href: str, label: str) -> DouyinContentMeta | None:
    """Use the title and canonical URL of a link shown in the search results."""
    if not isinstance(href, str) or not text(label):
        return None
    try:
        url = urlsplit(href)
    except ValueError:
        return None
    if url.scheme != "https" or url.netloc not in {"www.douyin.com", "douyin.com"}:
        return None
    route = re.fullmatch(r"/(video|note)/([0-9]+)/?", url.path)
    if route:
        kind, work_id = route.groups()
    elif url.path.startswith("/search/"):
        kind, work_id = "video", parse_qs(url.query).get("modal_id", [""])[0]
    else:
        return None
    return candidate({"aweme_id": work_id, "desc": label, "aweme_type": 68 if kind == "note" else 0})


def visible_works(page: Any, limit: int) -> list[DouyinContentMeta]:
    """Read ordinary rendered links on the official search page, skipping other navigation."""
    links = page.locator('a[href*="/video/"], a[href*="/note/"], a[href*="modal_id="]')
    cards = links.evaluate_all("""
        links => links.filter(a => a.getClientRects().length && !a.closest('nav,aside,header,footer,[hidden],[aria-hidden="true"]')
          && getComputedStyle(a).visibility === 'visible' && Number(getComputedStyle(a).opacity) > 0).slice(0, 60)
          .map(a => [a.href, a.title || a.getAttribute('aria-label') ||
            a.querySelector('img[alt]')?.alt || a.innerText])
    """)
    results: dict[str, DouyinContentMeta] = {}
    for href, label in cards:
        meta = visible_candidate(href, label)
        if meta:
            results.setdefault(meta.aweme_id, meta)
        if len(results) >= limit:
            break
    return list(results.values())
