from __future__ import annotations

import locale
import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path


class FFmpegNotFoundError(Exception):
    pass


@lru_cache(maxsize=1)
def ensure_ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if path:
        return str(Path(path).resolve())

    if os.name == "nt":
        local_app_data = Path(os.environ.get("LOCALAPPDATA", ""))
        candidates = [local_app_data / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe"]
        packages = local_app_data / "Microsoft" / "WinGet" / "Packages"
        try:
            if packages.is_dir():
                candidates.extend(packages.glob("*FFmpeg*/*/bin/ffmpeg.exe"))
        except OSError:
            pass
        for candidate in candidates:
            try:
                if candidate.is_file():
                    return str(candidate.resolve())
            except OSError:
                continue

    raise FFmpegNotFoundError(
        "未找到 FFmpeg。Windows 请确认 ffmpeg.exe 所在目录已加入 PATH，"
        "然后关闭并重新打开终端；macOS 可执行 `brew install ffmpeg`。"
    )


def extract_audio(
    video_path: Path,
    audio_path: Path,
    *,
    sample_rate: int = 16000,
    audio_format: str = "wav",
) -> Path:
    ffmpeg_path = ensure_ffmpeg()
    audio_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        ffmpeg_path,
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-acodec",
        "pcm_s16le" if audio_format == "wav" else "libmp3lame",
        "-ar",
        str(sample_rate),
        "-ac",
        "1",
        str(audio_path),
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding=locale.getpreferredencoding(False),
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 抽音频失败:\n{proc.stderr}")
    return audio_path
