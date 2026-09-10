from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from script.douyin_resolver import DouyinContentMeta, expand_share_url
from script.extractors.base import ExtractorFailure
from script.paths import PROJECT_ROOT

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


class _SilentLogger:
    def debug(self, message: str) -> None:
        pass

    info = debug
    warning = debug
    error = debug


def _best_media_url(info: dict[str, Any]) -> str:
    direct = info.get("url")
    if isinstance(direct, str) and direct.startswith(("http://", "https://")):
        return direct

    formats = info.get("formats") or []
    candidates = [
        item
        for item in formats
        if isinstance(item, dict)
        and isinstance(item.get("url"), str)
        and item["url"].startswith(("http://", "https://"))
        and item.get("vcodec") != "none"
    ]
    if not candidates:
        raise ExtractorFailure("yt-dlp 未返回可下载的视频地址")
    candidates.sort(
        key=lambda item: (
            item.get("ext") == "mp4",
            item.get("height") or 0,
            item.get("tbr") or 0,
        ),
        reverse=True,
    )
    return str(candidates[0]["url"])


def _cover_url(info: dict[str, Any]) -> str | None:
    thumbnail = info.get("thumbnail")
    if isinstance(thumbnail, str):
        return thumbnail
    thumbnails = info.get("thumbnails") or []
    for item in reversed(thumbnails):
        if isinstance(item, dict) and isinstance(item.get("url"), str):
            return str(item["url"])
    return None


def _meta_from_info(info: dict[str, Any], source_url: str) -> DouyinContentMeta:
    aweme_id = str(info.get("id") or "")
    if not aweme_id:
        raise ExtractorFailure("yt-dlp 返回结果缺少作品 ID")
    title = str(info.get("description") or info.get("title") or f"douyin_{aweme_id}")
    author = str(info.get("uploader") or info.get("channel") or "")
    return DouyinContentMeta(
        aweme_id=aweme_id,
        title=title,
        author=author,
        source_url=source_url,
        content_type="video",
        download_url=_best_media_url(info),
        cover_url=_cover_url(info),
    )


@dataclass
class YtDlpExtractor:
    """Fallback extractor maintained independently by the yt-dlp project."""

    cookie_file: Path | None = None
    browser: str | None = None
    browser_profile: str | None = None
    name: str = "yt_dlp"

    @classmethod
    def from_environment(cls) -> YtDlpExtractor:
        cookie_value = os.environ.get("DOUYIN_COOKIES_FILE", "").strip()
        browser_value = os.environ.get("DOUYIN_COOKIES_FROM_BROWSER", "").strip()
        browser = None
        profile = None
        if browser_value:
            browser, _, profile_value = browser_value.partition(":")
            profile = profile_value or None
        default_cookie_file = PROJECT_ROOT / ".browser-profile" / "douyin" / "cookies.txt"
        return cls(
            cookie_file=(
                Path(cookie_value).expanduser()
                if cookie_value
                else default_cookie_file if default_cookie_file.is_file() else None
            ),
            browser=browser or None,
            browser_profile=profile,
        )

    def _options(self) -> dict[str, Any]:
        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "noplaylist": True,
            "logger": _SilentLogger(),
        }
        if self.cookie_file:
            if not self.cookie_file.is_file():
                raise ExtractorFailure(f"DOUYIN_COOKIES_FILE 不存在: {self.cookie_file}")
            options["cookiefile"] = str(self.cookie_file)
        if self.browser:
            options["cookiesfrombrowser"] = (
                self.browser,
                self.browser_profile,
                None,
                None,
            )
        return options

    def extract(self, share_text: str) -> DouyinContentMeta:
        try:
            import yt_dlp
        except ImportError as exc:
            raise ExtractorFailure(
                "未安装 yt-dlp；请重新执行 pip install -r requirements.txt"
            ) from exc

        share_url = expand_share_url(share_text)
        try:
            with yt_dlp.YoutubeDL(self._options()) as ydl:
                info = ydl.extract_info(share_url, download=False)
        except ExtractorFailure:
            raise
        except Exception as exc:
            message = ANSI_ESCAPE_RE.sub("", str(exc))
            code = "DOUYIN_YTDLP_FAILED"
            if "Fresh cookies" in message:
                message = (
                    "抖音要求新鲜 Cookie。推荐先运行 run-browser-login.bat 初始化专用浏览器；"
                    "也可设置 DOUYIN_COOKIES_FILE。"
                )
                code = "DOUYIN_COOKIE_REQUIRED"
            elif "Could not copy" in message and "cookie" in message.lower():
                message = (
                    "日常浏览器 Cookie 数据库正在使用，yt-dlp 无法复制。"
                    "请改用 run-browser-login.bat 初始化专用浏览器。"
                )
                code = "DOUYIN_COOKIE_DATABASE_LOCKED"
            raise ExtractorFailure(message, code=code) from exc

        if not isinstance(info, dict):
            raise ExtractorFailure("yt-dlp 未返回作品元数据")
        return _meta_from_info(info, share_url)
