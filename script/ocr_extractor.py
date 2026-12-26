from __future__ import annotations

from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
import logging
from pathlib import Path
import re
import time
from collections import deque
from typing import Iterable

import cv2
import numpy as np

from script.progress import report

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class OCRLine:
    timestamp: float
    text: str
    score: float


@dataclass
class OCRResult:
    text: str
    lines: list[OCRLine]
    sampled_frames: int
    ocr_frames: int
    duration_seconds: float

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "lines": [asdict(line) for line in self.lines],
            "sampled_frames": self.sampled_frames,
            "ocr_frames": self.ocr_frames,
            "duration_seconds": self.duration_seconds,
        }


def _normalize_text(text: str) -> str:
    text = re.sub(r"\s+", "", text or "")
    return text.strip("|丨_—-·• ")


def _active_runs(flags: np.ndarray, *, max_gap: int = 5) -> list[tuple[int, int]]:
    indexes = np.flatnonzero(flags)
    if indexes.size == 0:
        return []
    runs: list[tuple[int, int]] = []
    start = previous = int(indexes[0])
    for raw in indexes[1:]:
        current = int(raw)
        if current - previous > max_gap + 1:
            runs.append((start, previous + 1))
            start = current
        previous = current
    runs.append((start, previous + 1))
    return runs


def _subtitle_line_crops(frame: np.ndarray) -> list[np.ndarray]:
    """Locate one or two likely subtitle rows in the lower part of a frame."""
    height, width = frame.shape[:2]
    region_top = int(height * 0.55)
    region_bottom = min(height, int(height * 0.98))
    region = frame[region_top:region_bottom]
    if region.size == 0:
        return []

    brightness = np.max(region, axis=2)
    mask = np.where(brightness >= 70, 255, 0).astype(np.uint8)
    mask = cv2.morphologyEx(
        mask,
        cv2.MORPH_CLOSE,
        np.ones((3, 3), dtype=np.uint8),
    )
    row_threshold = max(10, int(width * 0.004))
    row_runs = _active_runs(np.count_nonzero(mask, axis=1) >= row_threshold)

    candidates: list[tuple[int, int, int, int, np.ndarray]] = []
    for y1, y2 in row_runs:
        line_height = y2 - y1
        if line_height < max(12, int(height * 0.012)):
            continue
        band = mask[y1:y2]
        col_threshold = max(2, int(line_height * 0.05))
        active_columns = np.flatnonzero(
            np.count_nonzero(band, axis=0) >= col_threshold
        )
        if active_columns.size == 0:
            continue
        x1 = int(active_columns[0])
        x2 = int(active_columns[-1]) + 1
        line_width = x2 - x1
        global_center = region_top + (y1 + y2) / 2
        if global_center < height * 0.66:
            continue
        if line_width < width * 0.12 or line_width / max(line_height, 1) < 2.2:
            continue

        pad_x = max(12, int(width * 0.01))
        pad_y = max(6, int(line_height * 0.18))
        crop = region[
            max(0, y1 - pad_y) : min(region.shape[0], y2 + pad_y),
            max(0, x1 - pad_x) : min(width, x2 + pad_x),
        ]
        candidates.append((region_top + y1, region_top + y2, x1, x2, crop))

    if not candidates:
        return []

    candidates.sort(key=lambda item: item[1])
    chosen = [candidates[-1]]
    if len(candidates) >= 2:
        previous = candidates[-2]
        current = candidates[-1]
        gap = current[0] - previous[1]
        max_height = max(previous[1] - previous[0], current[1] - current[0])
        if gap <= max(24, int(max_height * 0.9)):
            chosen.insert(0, previous)
    return [item[4] for item in chosen]


def _visual_signature(image: np.ndarray) -> np.ndarray:
    brightness = np.max(image, axis=2)
    mask = np.where(brightness >= 70, 255, 0).astype(np.uint8)
    return cv2.resize(mask, (128, 32), interpolation=cv2.INTER_AREA) >= 96


def _signature_distance(left: np.ndarray, right: np.ndarray) -> float:
    return float(np.count_nonzero(left != right) / left.size)


def merge_ocr_lines(lines: Iterable[OCRLine]) -> list[OCRLine]:
    """Remove repeated karaoke frames and join rolling subtitle overlaps."""
    merged: list[OCRLine] = []
    for source in lines:
        text = _normalize_text(source.text)
        if len(text) < 2:
            continue
        line = OCRLine(source.timestamp, text, source.score)
        if not merged:
            merged.append(line)
            continue

        previous = merged[-1]
        if line.text == previous.text:
            if line.score > previous.score:
                merged[-1] = line
            continue

        similarity = SequenceMatcher(None, previous.text, line.text).ratio()
        if previous.text in line.text and line.timestamp - previous.timestamp <= 4:
            merged[-1] = line
            continue
        if line.text in previous.text and line.timestamp - previous.timestamp <= 4:
            continue
        if similarity >= 0.88 and line.timestamp - previous.timestamp <= 4:
            if len(line.text) > len(previous.text) or line.score > previous.score:
                merged[-1] = line
            continue

        max_overlap = min(len(previous.text), len(line.text), 16)
        overlap = 0
        for size in range(max_overlap, 1, -1):
            if previous.text[-size:] == line.text[:size]:
                overlap = size
                break
        if overlap >= 2:
            merged[-1] = OCRLine(
                previous.timestamp,
                previous.text + line.text[overlap:],
                min(previous.score, line.score),
            )
            continue
        merged.append(line)
    return merged


class LocalOCREngine:
    def __init__(self) -> None:
        from rapidocr import RapidOCR

        self.engine = RapidOCR(params={"Global.log_level": "warning"})

    def recognize_line(self, image: np.ndarray) -> OCRLine | None:
        result = self.engine(
            image,
            use_det=False,
            use_cls=False,
            use_rec=True,
            text_score=0.65,
        )
        texts = list(result.txts or [])
        scores = list(result.scores or [])
        if not texts:
            return None
        text = _normalize_text("".join(texts))
        score = float(sum(scores) / len(scores)) if scores else 0.0
        if len(text) < 2 or score < 0.65:
            return None
        return OCRLine(0.0, text, round(score, 5))

    def recognize_image(self, image_path: Path) -> list[OCRLine]:
        result = self.engine(str(image_path), text_score=0.65)
        texts = list(result.txts or [])
        scores = list(result.scores or [])
        return [
            OCRLine(0.0, text, round(float(score), 5))
            for text, score in zip(texts, scores)
            if len(_normalize_text(text)) >= 2 and float(score) >= 0.65
        ]


def extract_video_subtitles(
    video_path: Path,
    *,
    sample_fps: float = 2.0,
    change_threshold: float = 0.045,
    engine: LocalOCREngine | None = None,
) -> OCRResult:
    started = time.perf_counter()
    ocr = engine or LocalOCREngine()
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise RuntimeError(f"无法打开视频进行字幕识别: {video_path}")

    fps = float(capture.get(cv2.CAP_PROP_FPS) or 25.0)
    duration = float(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0) / fps
    step = max(1, int(round(fps / max(sample_fps, 0.1))))
    frame_index = 0
    sampled_frames = 0
    ocr_frames = 0
    signatures: deque[np.ndarray] = deque(maxlen=8)
    found: list[OCRLine] = []
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            if frame_index % step != 0:
                frame_index += 1
                continue
            sampled_frames += 1
            timestamp = frame_index / fps
            report("ocr", timestamp, duration, "seconds")
            frame_index += 1
            crops = _subtitle_line_crops(frame)
            for crop in crops:
                signature = _visual_signature(crop)
                if signatures and min(
                    _signature_distance(signature, old) for old in signatures
                ) < change_threshold:
                    continue
                signatures.append(signature)
                recognized = ocr.recognize_line(crop)
                ocr_frames += 1
                if recognized is not None:
                    found.append(
                        OCRLine(timestamp, recognized.text, recognized.score)
                    )
    finally:
        capture.release()

    lines = merge_ocr_lines(found)
    return OCRResult(
        text="\n".join(line.text for line in lines),
        lines=lines,
        sampled_frames=sampled_frames,
        ocr_frames=ocr_frames,
        duration_seconds=round(time.perf_counter() - started, 3),
    )
