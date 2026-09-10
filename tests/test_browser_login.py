from __future__ import annotations

import unittest
from unittest.mock import patch

from script import douyin_browser_login


class BrowserLoginCommandTests(unittest.TestCase):
    @patch("script.douyin_browser_login.configure_logging")
    @patch("script.douyin_browser_login.open_login_window")
    def test_main_initializes_logging_and_opens_window(self, open_window, configure) -> None:
        self.assertEqual(douyin_browser_login.main(), 0)
        configure.assert_called_once()
        open_window.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
