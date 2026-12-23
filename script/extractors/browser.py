from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import quote

from script.douyin_resolver import (
    DouyinContentMeta,
    _meta_from_aweme_item,
    expand_share_url,
    extract_aweme_id,
    parse_share_page_html,
)
from script.extractors.base import ExtractorFailure
from script.paths import PROJECT_ROOT

LOGGER = logging.getLogger(__name__)
_PROFILE_LOCK = threading.Lock()


def _require_accessible_page(title: str, description: str) -> None:
    """Report an access prompt as a prompt, not as zero search results."""
    if "验证码" in title or "安全验证" in title or "请完成下列验证" in description:
        raise ExtractorFailure(
            "抖音要求你完成页面验证。请在抖音网页上操作，复制作品链接回「收集」。",
            code="DOUYIN_VERIFICATION_REQUIRED",
        )
    if any(text in description for text in ("登录后才能搜索", "请登录后搜索", "登录后查看搜索结果")):
        raise ExtractorFailure(
            "搜索需要登录。请使用配套服务的 run-browser-login.bat 手动登录。",
            code="DOUYIN_BROWSER_LOGIN_REQUIRED",
        )
_AWEME_API_MARKERS = (
    "/aweme/v1/web/aweme/detail/",
    "/aweme/v1/web/aweme/post/",
    "/aweme/v1/web/general/search/",
)


def _write_netscape_cookies(context: Any, target: Path) -> int:
    """Export the isolated profile cookies for non-browser fallbacks.

    The file stays inside the ignored browser-profile directory.  This avoids
    reading Chrome's locked cookie database and gives yt-dlp a stable fallback.
    """
    cookies = context.cookies("https://www.douyin.com/")
    lines = ["# Netscape HTTP Cookie File", "# Generated locally; do not share."]
    for cookie in cookies:
        domain = str(cookie.get("domain") or "")
        if not domain:
            continue
        include_subdomains = "TRUE" if domain.startswith(".") else "FALSE"
        secure = "TRUE" if cookie.get("secure") else "FALSE"
        expires = int(cookie.get("expires") or 0)
        lines.append(
            "\t".join(
                (
                    domain,
                    include_subdomains,
                    str(cookie.get("path") or "/"),
                    secure,
                    str(max(expires, 0)),
                    str(cookie.get("name") or ""),
                    str(cookie.get("value") or ""),
                )
            )
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return max(0, len(lines) - 2)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _find_aweme_item(value: Any) -> dict[str, Any] | None:
    """Find a work node in known API shapes without tying us to one endpoint."""
    if isinstance(value, dict):
        detail = value.get("aweme_detail")
        if isinstance(detail, dict):
            return detail
        for key in ("aweme_list", "item_list"):
            items = value.get(key)
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict) and (
                        item.get("aweme_id") or item.get("video") or item.get("images")
                    ):
                        return item
        if value.get("aweme_id") and ("video" in value or "images" in value):
            return value
        for child in value.values():
            found = _find_aweme_item(child)
            if found:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_aweme_item(child)
            if found:
                return found
    return None


def _find_aweme_items(value: Any) -> list[dict[str, Any]]:
    """Collect every unique work from detail, search, and related API shapes."""
    items: list[dict[str, Any]] = []
    seen: set[str] = set()

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("aweme_id") and ("video" in node or "images" in node):
                aweme_id = str(node.get("aweme_id"))
                if aweme_id not in seen:
                    seen.add(aweme_id)
                    items.append(node)
                return
            for key in ("aweme_detail", "aweme_info"):
                child = node.get(key)
                if isinstance(child, dict):
                    visit(child)
            mix = node.get("aweme_mix_info")
            if isinstance(mix, dict):
                visit(mix.get("mix_items"))
            for key in ("aweme_list", "item_list", "data"):
                visit(node.get(key))
        elif isinstance(node, list):
            for child in node:
                visit(child)

    visit(value)
    return items


def _select_target_item(
    captured: list[tuple[str, dict[str, Any]]],
    target_id: str | None,
) -> dict[str, Any] | None:
    """Select only the work requested by the final page URL.

    A video page also loads related and favorite feeds. Never use their first or
    last item as a fallback, otherwise a valid request can silently return the
    wrong work.
    """
    if target_id:
        for _, item in captured:
            if str(item.get("aweme_id") or item.get("awemeId") or "") == target_id:
                return item
        return None

    detail_items = [
        item
        for response_url, item in captured
        if "/aweme/v1/web/aweme/detail/" in response_url
    ]
    return detail_items[0] if len(detail_items) == 1 else None


def _playwright_imports():
    try:
        from playwright.sync_api import Error, TimeoutError, sync_playwright
    except ImportError as exc:
        raise ExtractorFailure(
            "未安装 Playwright。请在项目虚拟环境中执行 pip install -r requirements.txt。",
            code="DOUYIN_BROWSER_DEPENDENCY_MISSING",
        ) from exc
    return sync_playwright, Error, TimeoutError


@dataclass
class PersistentBrowserExtractor:
    """Resolve works through an isolated, persistent Chrome login profile."""

    profile_dir: Path
    channel: str = "chrome"
    headless: bool = False
    timeout_ms: int = 45_000
    capture_wait_ms: int = 8_000
    enabled: bool = True
    name: str = "persistent_browser"

    @classmethod
    def from_environment(cls) -> PersistentBrowserExtractor:
        profile_value = os.environ.get("DOUYIN_BROWSER_PROFILE_DIR", "").strip()
        timeout = int(os.environ.get("DOUYIN_BROWSER_TIMEOUT_MS", "45000"))
        capture_wait = int(os.environ.get("DOUYIN_BROWSER_CAPTURE_WAIT_MS", "8000"))
        return cls(
            profile_dir=(
                Path(profile_value).expanduser()
                if profile_value
                else PROJECT_ROOT / ".browser-profile" / "douyin"
            ),
            channel=os.environ.get("DOUYIN_BROWSER_CHANNEL", "chrome").strip()
            or "chrome",
            # Login is explicitly opened headful by open_login_window(). Normal
            # API requests should stay headless so a user closing a surprise
            # window cannot terminate an in-flight extraction.
            headless=_env_bool("DOUYIN_BROWSER_HEADLESS", True),
            timeout_ms=max(timeout, 5_000),
            capture_wait_ms=max(capture_wait, 0),
            enabled=_env_bool("DOUYIN_BROWSER_ENABLED", True),
        )

    def _launch(self, playwright: Any, *, headless: bool | None = None):
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        return playwright.chromium.launch_persistent_context(
            user_data_dir=str(self.profile_dir.resolve()),
            channel=self.channel,
            headless=self.headless if headless is None else headless,
            locale="zh-CN",
            viewport={"width": 1365, "height": 900},
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--disable-session-crashed-bubble",
            ],
        )

    def _new_page(self, context: Any):
        """Always create a request-owned page instead of reusing a restored tab."""
        page = context.new_page()
        page.set_default_timeout(self.timeout_ms)
        return page

    def _wait_for_capture(self, page: Any, captured: list[Any]) -> None:
        remaining = self.capture_wait_ms
        while remaining > 0 and not captured:
            if page.is_closed():
                raise ExtractorFailure(
                    "抖音页面在数据读取完成前被关闭，请重试。",
                    code="DOUYIN_BROWSER_PAGE_CLOSED",
                )
            interval = min(500, remaining)
            page.wait_for_timeout(interval)
            remaining -= interval

    def extract(self, share_text: str) -> DouyinContentMeta:
        if not self.enabled:
            raise ExtractorFailure(
                "专用浏览器解析器已由 DOUYIN_BROWSER_ENABLED=0 禁用",
                code="DOUYIN_BROWSER_DISABLED",
            )

        share_url = expand_share_url(share_text)
        sync_playwright, playwright_error, timeout_error = _playwright_imports()
        if not _PROFILE_LOCK.acquire(timeout=120):
            raise ExtractorFailure(
                "专用浏览器正在处理另一个请求，请稍后重试",
                code="DOUYIN_BROWSER_BUSY",
            )

        try:
            LOGGER.info(
                "douyin.browser.launching",
                extra={"event": "browser.launching", "stage": "resolve", "extractor": self.name},
            )
            captured: list[tuple[str, dict[str, Any]]] = []
            with sync_playwright() as playwright:
                context = self._launch(playwright)
                try:
                    page = self._new_page(context)

                    def capture_response(response: Any) -> None:
                        content_type = response.headers.get("content-type", "").lower()
                        if not (
                            "json" in content_type
                            or any(marker in response.url for marker in _AWEME_API_MARKERS)
                        ):
                            return
                        try:
                            payload = response.json()
                        except Exception:
                            return
                        item = _find_aweme_item(payload)
                        if item:
                            captured.append((response.url, item))

                    page.on("response", capture_response)
                    page.goto(share_url, wait_until="domcontentloaded", timeout=self.timeout_ms)
                    self._wait_for_capture(page, captured)

                    cookie_file = self.profile_dir / "cookies.txt"
                    cookie_count = _write_netscape_cookies(context, cookie_file)
                    LOGGER.info(
                        "douyin.browser.cookies_exported",
                        extra={
                            "event": "browser.cookies_exported",
                            "stage": "resolve",
                            "extractor": self.name,
                            "cookie_count": cookie_count,
                        },
                    )

                    if page.is_closed():
                        raise ExtractorFailure(
                            "抖音页面在数据读取完成前被关闭，请重试。",
                            code="DOUYIN_BROWSER_PAGE_CLOSED",
                        )

                    html = page.content()
                    try:
                        target_id = extract_aweme_id(page.url, html)
                    except Exception:
                        target_id = None
                    item = _select_target_item(captured, target_id)
                    if item:
                        LOGGER.info(
                            "douyin.browser.response_captured",
                            extra={
                                "event": "browser.response_captured",
                                "stage": "resolve",
                                "extractor": self.name,
                            },
                        )
                        return _meta_from_aweme_item(item, share_url)

                    try:
                        return parse_share_page_html(html, page.url, share_url)
                    except Exception:
                        pass

                    current_url = page.url.lower()
                    if "passport" in current_url or "login" in current_url:
                        raise ExtractorFailure(
                            "专用浏览器尚未登录抖音。请先运行 run-browser-login.bat。",
                            code="DOUYIN_BROWSER_LOGIN_REQUIRED",
                        )
                    raise ExtractorFailure(
                        "专用浏览器未捕获到作品数据。请运行 run-browser-login.bat 确认登录，"
                        "并在打开的窗口中验证该链接可正常访问。",
                        code="DOUYIN_BROWSER_NO_DATA",
                    )
                finally:
                    context.close()
        except ExtractorFailure:
            raise
        except timeout_error as exc:
            raise ExtractorFailure(
                f"专用浏览器加载抖音页面超时（{self.timeout_ms}ms）",
                code="DOUYIN_BROWSER_TIMEOUT",
            ) from exc
        except playwright_error as exc:
            message = str(exc)
            if "Executable doesn't exist" in message:
                message = (
                    f"未找到浏览器通道 {self.channel!r}。请安装 Chrome，或设置 "
                    "DOUYIN_BROWSER_CHANNEL=msedge。"
                )
            raise ExtractorFailure(
                message,
                code="DOUYIN_BROWSER_LAUNCH_FAILED",
            ) from exc
        finally:
            _PROFILE_LOCK.release()

    def _discover(
        self,
        navigation_url: str,
        *,
        response_marker: str,
        limit: int,
        exclude_target: bool = False,
    ) -> list[DouyinContentMeta]:
        if not self.enabled:
            raise ExtractorFailure(
                "专用浏览器已禁用",
                code="DOUYIN_BROWSER_DISABLED",
            )
        sync_playwright, playwright_error, timeout_error = _playwright_imports()
        if not _PROFILE_LOCK.acquire(timeout=120):
            raise ExtractorFailure(
                "专用浏览器正在处理另一个请求，请稍后重试",
                code="DOUYIN_BROWSER_BUSY",
            )
        try:
            captured: list[dict[str, Any]] = []
            seen: set[str] = set()
            with sync_playwright() as playwright:
                context = self._launch(playwright)
                try:
                    page = self._new_page(context)

                    def capture_response(response: Any) -> None:
                        if response_marker not in response.url:
                            return
                        try:
                            payload = response.json()
                        except Exception:
                            return
                        for item in _find_aweme_items(payload):
                            aweme_id = str(item.get("aweme_id") or "")
                            if aweme_id and aweme_id not in seen:
                                seen.add(aweme_id)
                                captured.append(item)

                    page.on("response", capture_response)
                    page.goto(
                        navigation_url,
                        wait_until="domcontentloaded",
                        timeout=self.timeout_ms,
                    )
                    for _ in range(4):
                        if page.is_closed():
                            raise ExtractorFailure(
                                "抖音搜索页面被提前关闭，请重试。",
                                code="DOUYIN_BROWSER_PAGE_CLOSED",
                            )
                        page.wait_for_timeout(2_000)
                        if not captured:
                            _require_accessible_page(page.title(), page.locator("body").inner_text()[:2500])
                        if len(captured) >= limit:
                            break
                        page.mouse.wheel(0, 1_600)

                    target_id = None
                    if exclude_target:
                        try:
                            target_id = extract_aweme_id(page.url, page.content())
                        except Exception:
                            target_id = None

                    results: list[DouyinContentMeta] = []
                    for item in captured:
                        aweme_id = str(item.get("aweme_id") or "")
                        if not aweme_id or aweme_id == target_id:
                            continue
                        source_url = f"https://www.douyin.com/video/{aweme_id}"
                        try:
                            meta = _meta_from_aweme_item(item, source_url)
                        except Exception:
                            continue
                        if meta.content_type == "image":
                            meta = replace(
                                meta,
                                source_url=f"https://www.douyin.com/note/{aweme_id}",
                            )
                        results.append(meta)
                        if len(results) >= limit:
                            break
                    return results
                finally:
                    context.close()
        except ExtractorFailure:
            raise
        except timeout_error as exc:
            raise ExtractorFailure(
                "抖音搜索页面加载超时",
                code="DOUYIN_DISCOVERY_TIMEOUT",
            ) from exc
        except playwright_error as exc:
            raise ExtractorFailure(
                str(exc),
                code="DOUYIN_DISCOVERY_BROWSER_FAILED",
            ) from exc
        finally:
            _PROFILE_LOCK.release()

    def discover_search(
        self,
        query: str,
        *,
        limit: int = 20,
    ) -> list[DouyinContentMeta]:
        query = query.strip()
        if not query:
            raise ExtractorFailure(
                "搜索关键词不能为空",
                code="INVALID_SEARCH_QUERY",
            )
        LOGGER.info(
            "douyin.discovery.search.started",
            extra={"event": "discovery.search.started", "stage": "discovery"},
        )
        return self._discover(
            f"https://www.douyin.com/search/{quote(query)}?type=video",
            response_marker="/aweme/v1/web/search/item/",
            limit=max(1, min(limit, 30)),
        )

    def discover_related(
        self,
        share_text: str,
        *,
        limit: int = 20,
    ) -> list[DouyinContentMeta]:
        share_url = expand_share_url(share_text)
        LOGGER.info(
            "douyin.discovery.related.started",
            extra={"event": "discovery.related.started", "stage": "discovery"},
        )
        return self._discover(
            share_url,
            response_marker="/aweme/v1/web/aweme/related/",
            limit=max(1, min(limit, 30)),
            exclude_target=True,
        )


def open_login_window() -> None:
    """Open the dedicated profile for a one-time interactive Douyin login."""
    extractor = PersistentBrowserExtractor.from_environment()
    sync_playwright, playwright_error, _ = _playwright_imports()
    if not _PROFILE_LOCK.acquire(timeout=5):
        raise ExtractorFailure(
            "专用浏览器正在使用中，请停止后端请求后重试",
            code="DOUYIN_BROWSER_BUSY",
        )
    try:
        with sync_playwright() as playwright:
            context = extractor._launch(playwright, headless=False)
            try:
                page = extractor._new_page(context)
                page.goto("https://www.douyin.com/", wait_until="domcontentloaded")
                print("\n专用浏览器已打开。请在窗口中登录抖音。")
                print("登录完成并确认首页可访问后，回到此窗口按 Enter 保存并退出。\n")
                input()
                cookies = context.cookies("https://www.douyin.com/")
                cookie_file = extractor.profile_dir / "cookies.txt"
                _write_netscape_cookies(context, cookie_file)
                marker = extractor.profile_dir / "login-state.json"
                marker.write_text(
                    json.dumps(
                        {"cookie_count": len(cookies), "channel": extractor.channel},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                print(f"登录状态已保存到专用目录：{extractor.profile_dir.resolve()}")
            finally:
                context.close()
    except playwright_error as exc:
        raise ExtractorFailure(
            f"无法打开专用浏览器：{exc}",
            code="DOUYIN_BROWSER_LAUNCH_FAILED",
        ) from exc
    finally:
        _PROFILE_LOCK.release()
