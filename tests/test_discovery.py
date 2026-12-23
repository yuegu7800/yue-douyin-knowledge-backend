import json
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import unquote, urlsplit

from script.discovery import candidate, visible_candidate, visible_works
from script.extractors.base import ExtractorFailure
from script.extractors.browser import PersistentBrowserExtractor, _find_aweme_items
from script.douyin_resolver import DouyinResolveError, expand_share_url, parse_share_page_html
from web.app import app

SEARCH = "https://www.douyin.com/search/逆光人像?type=video"


class DiscoveryTests(unittest.TestCase):
    def test_cards_do_not_require_a_media_address(self):
        row = {"aweme_id": "9000000000000000123", "desc": " 逆光\n人像 ", "author": {"nickname": " 小满 "},
               "video": {"duration": 16530, "cover": {"url_list": ["https://example.test/1.jpg"]}}}
        item = candidate(row)
        self.assertEqual(item.aweme_id, row["aweme_id"])
        self.assertEqual(item.title, "逆光 人像")
        self.assertEqual(item.author, "小满")
        self.assertEqual(item.duration_seconds, 17)
        self.assertEqual(item.cover_url, "https://example.test/1.jpg")
        self.assertEqual(item.download_url, "")
        self.assertEqual(item.image_urls, [])

    def test_image_card_and_collection_with_no_playback(self):
        row = {"aweme_id": "789", "caption": "光", "aweme_type": 68}
        items = _find_aweme_items({"data": [{"aweme_info": row}, {"aweme_info": row}]})
        self.assertEqual(items, [row])
        self.assertEqual(candidate(row).source_url, "https://www.douyin.com/note/789")

    def test_bad_cards_cannot_displace_valid_items(self):
        for malformed in ({"aweme_id": "../2", "title": "x"}, {"aweme_id": "0", "desc": "x"},
                          {"aweme_id": "5", "is_ads": True, "desc": "广告"}, {"aweme_id": "7"}):
            self.assertIsNone(candidate(malformed))
        good = {"aweme_id": "8", "desc": "城市日落", "author": [], "video": {"duration": "x"}}
        self.assertIsNone(candidate(good).duration_seconds)

    def test_public_link_shapes_and_wrong_domains(self):
        self.assertEqual(visible_candidate(SEARCH + "&modal_id=123", "人物").aweme_id, "123")
        self.assertEqual(visible_candidate("https://www.douyin.com/note/345", "图").content_type, "image")
        for url in ["https://example.org/video/999", "https://www.douyin.com/user/5", "javascript:void(0)"]:
            self.assertIsNone(visible_candidate(url, "text"))
        page = MagicMock()
        page.locator.return_value.evaluate_all.return_value = [
            ["https://www.douyin.com/video/5", "A"], ["https://www.douyin.com/video/5", "B"],
            ["https://www.douyin.com/video/6", "C"]]
        self.assertEqual([x.title for x in visible_works(page, 2)], ["A", "C"])

    def test_share_cleanup_and_first_real_work(self):
        self.assertEqual(expand_share_url("https://www.douyin.com/search/相机 “https://v.dou\u200byin.com/abc/”"), "https://v.douyin.com/abc/")
        for page in ("user/example", "search", "LIVE/123", "tag/xyz", "music", "hashtag/topic"):
            with self.assertRaises(DouyinResolveError):
                expand_share_url("https://www.douyin.com/" + page)

    def test_share_matches_requested_work_even_when_second(self):
        def item(num):
            return {"aweme_id":num,"desc":"画面"+num,"aweme_type":68,"images":[{"url_list":["https://example.test/p.jpg"]}]}
        html = '<script>window._ROUTER_DATA = ' + json.dumps({"item_list":[item("1"),item("2")]}) + '</script>'
        url = "https://www.douyin.com/note/2"
        self.assertEqual(parse_share_page_html(html, url, url).aweme_id, "2")
        with self.assertRaises(DouyinResolveError):
            parse_share_page_html(html, url, "https://www.douyin.com/note/3")

    def test_keyword_is_one_path_segment(self):
        obj = PersistentBrowserExtractor.from_environment()
        with patch.object(obj, "_discover", return_value=[]) as find:
            obj.discover_search("光/影?#", limit=75)
        path = urlsplit(find.call_args.args[0]).path
        self.assertEqual(path.count("/"), 2)
        self.assertEqual(unquote(path), "/search/光/影?#")
        self.assertEqual(find.call_args.kwargs["limit"], 30)
        self.assertFalse(find.call_args.kwargs["interactive"])

    def test_interactive_requires_local_explicit_request(self):
        client = app.test_client()
        payload = dict(query="摄影", interactive=True)
        headers = {"X-Source-Scout-Window": "open"}
        with patch.object(PersistentBrowserExtractor, "discover_search", return_value=[]) as find:
            for kwargs in ({}, {"headers":headers, "environ_base":{"REMOTE_ADDR":"192.0.2.2"}},
                           {"headers":dict(headers,Origin="https://example.test")}):
                self.assertEqual(client.post("/api/video/search",json=payload,**kwargs).status_code,400)
            self.assertFalse(find.called)
            self.assertEqual(client.post("/api/video/search", json=payload,headers=headers).status_code, 200)
            self.assertTrue(find.call_args.kwargs["interactive"])

    def test_normal_search_returns_new_metadata_without_media_address(self):
        meta=candidate({"aweme_id":"8","title":"城市日落","video":{"duration":65000}})
        with patch.object(PersistentBrowserExtractor, "discover_search",return_value=[meta]) as find:
            resp=app.test_client().post("/api/video/search",json={"query":"光影"})
            self.assertEqual(resp.json["items"][0]["duration_seconds"],65)
            self.assertNotIn("download_url",resp.json["items"][0])
            self.assertFalse(find.call_args.kwargs["interactive"])

    def test_no_browser_for_bad_input(self):
        with patch.object(PersistentBrowserExtractor, "discover_search") as find:
            for query in ["", " ", "x"*121, "..", 53]:
                self.assertEqual(app.test_client().post("/api/video/search",json={"query":query}).status_code,400)
            self.assertFalse(find.called)

    def page_scenario(self, interactive, titles):
        obj = PersistentBrowserExtractor.from_environment()
        page = MagicMock()
        page.url = SEARCH
        page.is_closed.return_value = False
        page.title.side_effect = titles
        results=page.locator.return_value
        results.inner_text.return_value = "没有更多了"
        results.evaluate_all.return_value = [["https://www.douyin.com/video/54", "示例"]]
        context=MagicMock()
        context.new_page.return_value=page
        with patch("script.extractors.browser._playwright_imports", return_value=(MagicMock(), OSError, TimeoutError)), \
                patch.object(obj, "_launch", return_value=context) as launch:
            try:
                return obj.discover_search("逆光人像",interactive=interactive)
            finally:
                self.assertEqual(launch.call_args.kwargs["headless"],False if interactive else None)
                context.close.assert_called_once()
                page.mouse.wheel.assert_not_called()

    def test_prompt_stops_unattended_search(self):
        with self.assertRaises(ExtractorFailure) as failed:
            self.page_scenario(False, ["安全验证"])
        self.assertEqual(failed.exception.code, "DOUYIN_VERIFICATION_REQUIRED")

    def test_person_finishes_verification_then_visible_works_are_used(self):
        items=self.page_scenario(True, ["安全验证","搜索结果"])
        self.assertEqual([i.aweme_id for i in items],["54"])

    def test_interactive_timeout_never_returns_verification_as_results(self):
        with self.assertRaises(ExtractorFailure) as failed:
            self.page_scenario(True, ["安全验证"] * 80)
        self.assertEqual(failed.exception.code, "DOUYIN_VERIFICATION_REQUIRED")


    def test_setup_distinguishes_optional_browser_from_missing_packages(self):
        from script.requirements_check import main
        with patch("script.requirements_check.browser_present", return_value=False), \
                patch("script.requirements_check.shutil.which", return_value="ffmpeg"), \
                patch("script.requirements_check.importlib.util.find_spec", return_value=True) as spec, \
                patch("builtins.print"):
            with patch("sys.argv", ["check"]):
                self.assertEqual(main(), 1)
            with patch("sys.argv", ["check", "--install"]):
                self.assertEqual(main(), 0)
                spec.return_value = None
                self.assertEqual(main(), 1)
