from __future__ import annotations

from script.extractors.browser import open_login_window
from script.observability import configure_logging
from script.paths import PROJECT_ROOT


def main() -> int:
    configure_logging(PROJECT_ROOT / "logs")
    try:
        open_login_window()
    except Exception as exc:
        print(f"专用浏览器登录初始化失败：{exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
