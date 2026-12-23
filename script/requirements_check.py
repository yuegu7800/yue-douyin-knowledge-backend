"""Report local dependencies without opening a browser or downloading a model."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import shutil
import sys


def browser_present(channel: str) -> bool | None:
    """None means that the install location is managed by Playwright or is unknown."""
    vendors = {"chrome": ("Google", "Chrome", "chrome"), "msedge": ("Microsoft", "Edge", "msedge")}
    if channel not in vendors:
        return None
    vendor, product, binary = vendors[channel]
    if any(shutil.which(cmd) for cmd in (binary, "google-chrome" if channel == "chrome" else "microsoft-edge")):
        return True
    if sys.platform != "win32":
        return None
    for key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(key)
        if base and (Path(base) / vendor / product / "Application" / (binary + ".exe")).is_file():
            return True
    return False


def main() -> int:
    print("探知 · 配套服务自检（不联网，不载入模型）")
    modules = ("flask", "requests", "rapidocr", "onnxruntime", "faster_whisper", "ctranslate2", "playwright", "zhconv", "yt_dlp")
    missing = [key for key in modules if importlib.util.find_spec(key) is None]
    print("Python", sys.version.split()[0], "· 依赖", "缺少 " + ", ".join(missing) if missing else "已安装")
    if missing:
        print("请重新运行 setup-windows.bat。")
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        print("FFmpeg 已找到。")
    else:
        print("语音功能需要 FFmpeg。请安装后重新打开终端。Windows 可用 winget install --id Gyan.FFmpeg -e")
    channel = os.environ.get("DOUYIN_BROWSER_CHANNEL", "").strip() or "chrome"
    found = browser_present(channel)
    print("搜索浏览器", channel, {True: "已找到", None: "请在搜索时确认", False: "未在标准目录找到"}[found])
    if found is False:
        print("搜索需要 Chrome，或将 DOUYIN_BROWSER_CHANNEL 设为 msedge 并安装 Edge。")
    print("服务默认在本机 5051 端口运行。实际搜索结果取决于平台。")
    # Optional features must not prevent caption-only use after installation.
    partial = not ffmpeg or found is False
    return int(bool(missing or (partial and "--install" not in sys.argv[1:])))


if __name__ == "__main__":
    raise SystemExit(main())
