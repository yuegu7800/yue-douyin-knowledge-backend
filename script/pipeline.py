from __future__ import annotations

import json
import logging
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, TypeVar

from script.audio_extractor import FFmpegNotFoundError, extract_audio
from script.config import Settings
from script.progress import report
from script.crosscheck import crosscheck
from script.douyin_resolver import DouyinContentMeta, resolve_douyin_share
from script.downloader import download_file
from script.errors import PipelineStageError
from script.ocr_extractor import LocalOCREngine, OCRResult, extract_video_subtitles
from script.transcriber import (
    TranscriptResult,
    build_transcription_hints,
    to_simplified_chinese,
    transcribe_audio,
)
from script.utils import build_output_dir

LOGGER = logging.getLogger(__name__)
T = TypeVar("T")


def _run_stage(
    stage: str,
    code: str,
    operation: Callable[[], T],
    *,
    retryable: bool = False,
) -> T:
    report(stage)
    LOGGER.info(
        "pipeline.stage.started",
        extra={"event": "stage.started", "stage": stage},
    )
    try:
        result = operation()
    except PipelineStageError:
        raise
    except Exception as exc:
        effective_code = (
            "FFMPEG_NOT_FOUND"
            if isinstance(exc, FFmpegNotFoundError)
            else str(getattr(exc, "code", code))
        )
        details = {"exception_type": type(exc).__name__}
        attempts = getattr(exc, "attempts", None)
        if attempts:
            details["attempts"] = attempts
        LOGGER.exception(
            "pipeline.stage.failed",
            extra={
                "event": "stage.failed",
                "stage": stage,
                "error_code": effective_code,
                "retryable": retryable,
            },
        )
        raise PipelineStageError(
            stage=stage,
            code=effective_code,
            message=str(exc) or f"{stage} 阶段失败",
            retryable=retryable,
            details=details,
        ) from exc
    LOGGER.info(
        "pipeline.stage.completed",
        extra={"event": "stage.completed", "stage": stage},
    )
    return result


def resolve_content_meta(share_text: str) -> DouyinContentMeta:
    """Use the configured resolver, starting with the public share page."""
    return resolve_douyin_share(share_text)


def _write_transcript_files(
    out_dir: Path,
    meta: DouyinContentMeta,
    body_text: str,
    *,
    segments: list[dict] | None = None,
    whisper_model: str | None = None,
    transcript_source: str | None = None,
    source_details: dict | None = None,
    extra_files: dict[str, str] | None = None,
) -> None:
    report("save")
    transcript_path = out_dir / "transcript.txt"
    transcript_json_path = out_dir / "transcript_segments.json"
    meta_path = out_dir / "meta.json"

    type_label = "图文" if meta.content_type == "image" else "视频"
    header_lines = [
        f"类型: {type_label}",
        f"标题: {to_simplified_chinese(meta.title)}",
        f"作者: {to_simplified_chinese(meta.author or '未知')}",
        f"作品ID: {meta.aweme_id}",
        f"来源: {meta.source_url}",
        f"提取方式: {transcript_source or 'metadata'}",
        f"处理时间: {datetime.now(timezone.utc).astimezone().isoformat()}",
        "",
        "--- 文案 ---",
        "",
    ]
    transcript_path.write_text(
        "\n".join(header_lines) + body_text + "\n",
        encoding="utf-8",
    )
    transcript_json_path.write_text(
        json.dumps(
            {
                "meta": asdict(meta),
                "segments": segments or [],
                "full_text": body_text,
                "transcript_source": transcript_source,
                "source_details": source_details or {},
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    files = {"transcript": transcript_path.name, **(extra_files or {})}
    meta_path.write_text(
        json.dumps(
            {
                **asdict(meta),
                "processed_at": datetime.now(timezone.utc).isoformat(),
                "whisper_model": whisper_model,
                "transcript_source": transcript_source,
                "source_details": source_details or {},
                "files": files,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def _process_image_note(
    meta: DouyinContentMeta,
    out_dir: Path,
    cfg: Settings,
) -> None:
    """图文：直接从 desc 提取配文字案，并下载图片。"""
    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    urls_path = out_dir / "image_urls.txt"
    urls_path.write_text("\n".join(meta.image_urls) + "\n", encoding="utf-8")

    image_paths: list[Path] = []
    for i, url in enumerate(meta.image_urls, start=1):
        ext = ".jpg"
        if ".png" in url.lower():
            ext = ".png"
        elif ".webp" in url.lower():
            ext = ".webp"
        dest = images_dir / f"{i:02d}{ext}"
        image_paths.append(dest)
        if not dest.is_file() or dest.stat().st_size == 0:
            _run_stage(
                "download",
                "MEDIA_DOWNLOAD_FAILED",
                lambda url=url, dest=dest: download_file(url, dest),
                retryable=True,
            )

    description = to_simplified_chinese(meta.title)
    segments: list[dict] = []
    ocr_lines: list[str] = []
    try:
        report("image_ocr", 0, len(image_paths), "pages")
        ocr = LocalOCREngine()
        for image_index, image_path in enumerate(image_paths, start=1):
            try:
                lines = ocr.recognize_image(image_path)
            except Exception:
                # One corrupt page must not suppress all remaining pages.
                LOGGER.warning("Image OCR unavailable on page %d", image_index, exc_info=True)
                continue
            finally:
                report("image_ocr", image_index, len(image_paths), "pages")
            for line in lines:
                text = to_simplified_chinese(line.text).strip()
                if text:
                    ocr_lines.append(text)
                    segments.append({"image_index": image_index, "text": text, "score": line.score})
    except Exception:
        LOGGER.exception(
            "pipeline.image_ocr.failed",
            extra={
                "event": "image_ocr.failed",
                "stage": "ocr",
                "error_code": "IMAGE_OCR_FAILED",
            },
        )
    if ocr_lines:
        ocr_path = out_dir / "transcript_ocr.txt"
        ocr_path.write_text("\n".join(ocr_lines) + "\n", encoding="utf-8")
    # Repeated headers belong to their own pages. Keep the body in segment
    # order so the vault can render page attribution without guessing.
    prefix = [description] if description and ocr_lines[:1] != [description] else []
    body = "\n".join([*prefix, *ocr_lines])
    _write_transcript_files(
        out_dir,
        meta,
        body,
        segments=segments,
        transcript_source="image_ocr" if ocr_lines else "description",
        source_details={"ocr_lines": len(ocr_lines), "image_files": [p.name for p in image_paths]},
        extra_files={
            "images_dir": images_dir.name,
            "image_urls": urls_path.name,
            **({"transcript_ocr": "transcript_ocr.txt"} if ocr_lines else {}),
        },
    )


def _process_video(
    meta: DouyinContentMeta,
    out_dir: Path,
    cfg: Settings,
) -> None:
    download_url_path = out_dir / "download_url.txt"

    if cfg.skip_transcribe:
        video_path = out_dir / "video.mp4"
        download_url_path.write_text(meta.download_url + "\n", encoding="utf-8")
        if not video_path.exists():
            _run_stage(
                "download",
                "MEDIA_DOWNLOAD_FAILED",
                lambda: download_file(meta.download_url, video_path),
                retryable=True,
            )
        _write_transcript_files(
            out_dir,
            meta,
            "",
            extra_files={
                "video": video_path.name,
                "download_url": download_url_path.name,
            },
        )
        return

    for stale_name in ("transcript_ocr.txt", "transcript_asr.txt"):
        stale_path = out_dir / stale_name
        if stale_path.is_file():
            stale_path.unlink()

    def ensure_video(video_path: Path) -> None:
        if not video_path.exists():
            _run_stage(
                "download",
                "MEDIA_DOWNLOAD_FAILED",
                lambda: download_file(meta.download_url, video_path),
                retryable=True,
            )

    def transcribe_from(video_path: Path, audio_path: Path) -> TranscriptResult:
        ensure_video(video_path)
        if not audio_path.exists():
            _run_stage(
                "audio_extract",
                "AUDIO_EXTRACTION_FAILED",
                lambda: extract_audio(
                    video_path,
                    audio_path,
                    sample_rate=cfg.audio_sample_rate,
                    audio_format=cfg.audio_format,
                ),
            )
        initial_prompt, hotwords = build_transcription_hints(
            meta.title,
            meta.author,
            cfg.hotwords,
        )
        return _run_stage(
            "transcribe",
            "TRANSCRIPTION_FAILED",
            lambda: transcribe_audio(
                audio_path,
                model_size=cfg.whisper_model,
                device=cfg.whisper_device,
                compute_type=cfg.whisper_compute_type,
                initial_prompt=initial_prompt,
                hotwords=hotwords,
            ),
            retryable=True,
        )

    def ocr_from(video_path: Path) -> OCRResult:
        ensure_video(video_path)
        return _run_stage(
            "ocr",
            "OCR_EXTRACTION_FAILED",
            lambda: extract_video_subtitles(video_path),
            retryable=False,
        )

    def ocr_is_sufficient(result: OCRResult) -> bool:
        text_length = len(result.text.replace("\n", "").strip())
        if not result.lines:
            return False
        # At the default two frame samples per second an occasional title
        # cannot stand in for a long talk. Explicit OCR mode remains available.
        if result.sampled_frames >= 240:
            active_minutes = {int(line.timestamp // 60) for line in result.lines}
            if len(active_minutes) < result.sampled_frames / 360 or len(result.lines) < result.sampled_frames / 120:
                return False
        average_score = sum(line.score for line in result.lines) / len(result.lines)
        return text_length >= 12 and len(result.lines) >= 2 and average_score >= 0.75

    def extract_from(
        video_path: Path,
        audio_path: Path,
    ) -> tuple[TranscriptResult, str, dict, dict[str, str]]:
        mode = cfg.transcription_mode
        ocr_raw_available = False
        if mode in {"auto", "ocr", "compare"}:
            try:
                ocr_result = ocr_from(video_path)
            except PipelineStageError as exc:
                if mode == "ocr" or exc.stage == "download":
                    raise
                LOGGER.warning(
                    "pipeline.ocr.fallback",
                    extra={
                        "event": "ocr.fallback",
                        "stage": "ocr",
                        "fallback": "asr",
                        "reason": "ocr_failed",
                    },
                )
            else:
                if ocr_result.text:
                    ocr_path = out_dir / "transcript_ocr.txt"
                    ocr_path.write_text(ocr_result.text + "\n", encoding="utf-8")
                    ocr_raw_available = True
                if mode == "ocr" or ocr_is_sufficient(ocr_result) or (
                    mode == "compare" and ocr_result.text
                ):
                    if not ocr_result.text:
                        raise PipelineStageError(
                            stage="ocr",
                            code="OCR_NO_TEXT",
                            message="未在视频画面中检测到可用字幕",
                            retryable=False,
                        )
                    segments = [
                        {
                            "start": round(line.timestamp, 2),
                            "end": round(line.timestamp, 2),
                            "text": line.text,
                            "score": line.score,
                        }
                        for line in ocr_result.lines
                    ]
                    details = {
                        "sampled_frames": ocr_result.sampled_frames,
                        "ocr_frames": ocr_result.ocr_frames,
                        "ocr_duration_seconds": ocr_result.duration_seconds,
                    }
                    files = {"transcript_ocr": "transcript_ocr.txt"}
                    if mode == "compare":
                        try:
                            voice = transcribe_from(video_path, audio_path)
                        except PipelineStageError as exc:
                            # Do not throw away working captions if the optional
                            # model cannot load or the video has no audio track.
                            details["review"] = {
                                "status": "asr_failed", "code": exc.code,
                                "compared": 0, "captions": len(segments), "differences": [],
                            }
                        else:
                            (out_dir / "transcript_asr.txt").write_text(voice.text + "\n", encoding="utf-8")
                            files["transcript_asr"] = "transcript_asr.txt"
                            details["review"] = crosscheck(segments, voice.segments)
                            details["whisper_model"] = cfg.whisper_model
                            if voice.text and not ocr_is_sufficient(ocr_result):
                                return voice, "asr", details, files
                    return TranscriptResult(ocr_result.text, segments), "video_ocr", details, files
                LOGGER.info(
                    "pipeline.ocr.fallback",
                    extra={
                        "event": "ocr.fallback",
                        "stage": "ocr",
                        "fallback": "asr",
                        "reason": "insufficient_text",
                    },
                )

        asr_result = transcribe_from(video_path, audio_path)
        if not asr_result.text.strip():
            raise PipelineStageError(
                stage="transcribe", code="NO_SPEECH",
                message="未检测到可转写的语音。可以试试字幕识别，或手动粘贴文案。",
            )
        asr_path = out_dir / "transcript_asr.txt"
        asr_path.write_text(asr_result.text + "\n", encoding="utf-8")
        return (
            asr_result,
            "asr",
            {
                "whisper_model": cfg.whisper_model,
                "ocr_fallback": ocr_raw_available,
                **({"review": crosscheck([], asr_result.segments)} if mode == "compare" else {}),
            },
            {
                **(
                    {"transcript_ocr": "transcript_ocr.txt"}
                    if ocr_raw_available
                    else {}
                ),
                "transcript_asr": asr_path.name,
            },
        )

    extra_files: dict[str, str] = {}
    if cfg.keep_media:
        video_path = out_dir / "video.mp4"
        audio_path = out_dir / f"audio.{cfg.audio_format}"
        download_url_path.write_text(meta.download_url + "\n", encoding="utf-8")
        result, transcript_source, source_details, source_files = extract_from(
            video_path,
            audio_path,
        )
        extra_files = {
            "video": video_path.name,
            "download_url": download_url_path.name,
            **({"audio": audio_path.name} if audio_path.exists() else {}),
            **source_files,
        }
    else:
        with tempfile.TemporaryDirectory(prefix=".media-", dir=out_dir) as temp_dir:
            temp_root = Path(temp_dir)
            result, transcript_source, source_details, source_files = extract_from(
                temp_root / "video.mp4",
                temp_root / f"audio.{cfg.audio_format}",
            )
            extra_files.update(source_files)

    _write_transcript_files(
        out_dir,
        meta,
        result.text,
        segments=result.segments,
        whisper_model=cfg.whisper_model if transcript_source == "asr" else None,
        transcript_source=transcript_source,
        source_details=source_details,
        extra_files=extra_files,
    )

    if not cfg.keep_media:
        # TemporaryDirectory owns this run's media. Do not remove standalone
        # files saved by a previous explicit --keep-media or video-only export.
        LOGGER.info(
            "pipeline.media.cleaned",
            extra={"event": "media.cleaned", "stage": "cleanup"},
        )


def process_douyin_share(
    share_text: str,
    settings: Settings | None = None,
) -> Path:
    """
    完整流水线：
    - 视频：下载 → 字幕 OCR；字幕不足时抽音频并使用 Whisper
    - 图文：提取 desc、下载图片并执行本地 OCR
    """
    cfg = settings or Settings()
    cfg.output_dir.mkdir(parents=True, exist_ok=True)

    meta = _run_stage(
        "resolve",
        "DOUYIN_RESOLVE_FAILED",
        lambda: resolve_content_meta(share_text),
        retryable=True,
    )
    out_dir = build_output_dir(cfg.output_dir, meta.aweme_id, meta.title)
    out_dir.mkdir(parents=True, exist_ok=True)

    if meta.content_type == "image":
        _process_image_note(meta, out_dir, cfg)
    else:
        _process_video(meta, out_dir, cfg)

    return out_dir


# 兼容旧调用名
resolve_video_meta = resolve_content_meta
