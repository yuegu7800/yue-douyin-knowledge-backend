from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

import zhconv

from script.progress import report


@dataclass
class TranscriptResult:
    text: str
    segments: list[dict]


RELATIONSHIP_TERMS = ("恋爱技巧", "高情商回复", "情感沟通", "亲密关系", "异地恋")


def build_transcription_hints(title: str = "", author: str = "", hotwords: str = "") -> tuple[str, str]:
    """Give explicit vocabulary priority and keep unrelated topics out of the prompt."""
    clean_title = re.sub(r"\s+", " ", title).strip()[:220]
    clean_author = re.sub(r"\s+", " ", author).strip()[:60]
    tags = re.findall(r"#([^#\s]+)", clean_title)
    supplied = [word.strip() for word in re.split(r"[,，、\n]+", hotwords[:160]) if word.strip()]
    terms = [*supplied, *tags]
    if not supplied and any(term in clean_title for term in RELATIONSHIP_TERMS):
        terms.extend(("顾虑", "思绪", "直白表达"))

    context_parts = ["以下是简体中文短视频的口播原文，请准确转写，不要改写。"]
    if clean_title:
        context_parts.append(f"视频标题：{clean_title}")
    if clean_author:
        context_parts.append(f"作者：{clean_author}")

    return " ".join(context_parts), ", ".join(dict.fromkeys(terms))


def to_simplified_chinese(text: str) -> str:
    """Whisper 中文常输出繁体，统一转为简体。"""
    return zhconv.convert(text, "zh-cn")


def transcribe_audio(
    audio_path: Path,
    *,
    model_size: str = "small",
    device: str = "auto",
    compute_type: str = "default",
    language: str = "zh",
    initial_prompt: str | None = None,
    hotwords: str | None = None,
) -> TranscriptResult:
    """
    使用本地 faster-whisper 转写（无需任何云端 API）。
    首次运行会自动下载模型权重。
    """
    from faster_whisper import WhisperModel

    # A cached model should work with no network and no remote update check.
    from huggingface_hub.errors import LocalEntryNotFoundError

    try:
        model = WhisperModel(
            model_size, device=device, compute_type=compute_type, local_files_only=True
        )
    except LocalEntryNotFoundError:
        model = WhisperModel(model_size, device=device, compute_type=compute_type)
    segments_iter, info = model.transcribe(
        str(audio_path),
        language=language,
        vad_filter=True,
        beam_size=5,
        initial_prompt=initial_prompt,
        hotwords=hotwords,
    )

    lines: list[str] = []
    segment_records: list[dict] = []
    duration = float(getattr(info, "duration", 0) or 0)
    report("transcribe", 0, duration, "seconds")
    for seg in segments_iter:
        report("transcribe", seg.end, duration, "seconds")
        text = to_simplified_chinese(seg.text.strip())
        if not text:
            continue
        lines.append(text)
        segment_records.append(
            {
                "start": round(seg.start, 2),
                "end": round(seg.end, 2),
                "text": text,
            }
        )

    full_text = to_simplified_chinese("\n".join(lines))
    return TranscriptResult(text=full_text, segments=segment_records)
