from __future__ import annotations

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests

from script.douyin_resolver import SHARE_PAGE_UA
from script.progress import report


def download_file(url: str, dest: Path, chunk_size: int = 1024 * 256) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    headers = {
        "User-Agent": SHARE_PAGE_UA,
        "Referer": "https://www.iesdouyin.com/",
    }
    pending = None
    try:
        with requests.get(url, headers=headers, stream=True, timeout=(12, 90)) as resp:
            resp.raise_for_status()
            content_type = resp.headers.get("Content-Type", "").lower()
            if "text/html" in content_type or "application/json" in content_type:
                raise ValueError("下载地址返回了网页而非媒体，请检查作品是否公开。")
            with NamedTemporaryFile(dir=dest.parent, suffix=".part", delete=False) as f:
                pending = Path(f.name)
                length = resp.headers.get("Content-Length", "")
                total = int(length) if length.isdigit() and len(length) < 20 else 0
                for chunk in resp.iter_content(chunk_size=chunk_size):
                    if chunk:
                        f.write(chunk)
                        report("download", f.tell(), total, "bytes")
                if f.tell() == 0:
                    raise ValueError("下载结果为空，请稍后重试。")
        os.replace(pending, dest)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)
    return dest
