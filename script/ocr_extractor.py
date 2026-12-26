from __future__ import annotations

from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
import logging
from pathlib import Path
import re
import time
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


def _outlined_subtitle(frame: np.ndarray) -> np.ndarray | None:
    """Separate a centred line of coloured outlines from a bright slide or table.

    Look for a repeated hue, not a specific creator's colour. Ordinary white
    captions still use the luminance path. Recognise the original RGB crop.
    """
    height, width = frame.shape[:2]
    region = frame[int(height * 0.63):int(height * 0.98)]
    if not region.size or width < 64:
        return None
    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
    mid = hsv[:, width * 3 // 8:width * 5 // 8]
    vivid = cv2.inRange(mid, (0, 80, 160), (179, 255, 255))
    minimum = max(24, int(width * height * 0.00045))
    if cv2.countNonZero(vivid) < minimum:
        return None
    histogram = cv2.calcHist([mid], [0], vivid, [36], [0, 180]).ravel()
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(5, height // 48), max(3, height // 120)))
    for index in np.argsort(histogram)[::-1][:3]:
        if histogram[index] < minimum / 4:
            break
        hue = int(index) * 5 + 2
        mask = cv2.inRange(hsv, (max(0, hue-11), 73, 150), (min(179, hue+11), 255, 255))
        if hue < 11 or hue + 11 >= 180:
            other = hue + 180 if hue < 11 else hue - 180
            mask |= cv2.inRange(hsv, (max(0, other-11), 73, 150), (min(179, other+11), 255, 255))
        joined = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        contours = cv2.findContours(joined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        for contour in sorted(contours, key=cv2.contourArea, reverse=True):
            x, y, w, h = cv2.boundingRect(contour)
            if not (max(12, height * .023) <= h <= height * .1 and 1.35*h <= w <= .96*width):
                continue
            if abs(x + w / 2 - width / 2) > width * .052:
                continue
            band = mask[y:y+h, x:x+w]
            fill = cv2.countNonZero(band) / (w * h)
            if not .1 <= fill <= .56:
                continue
            # Outlines surround light glyphs. A solid rectangle, an icon or
            # a coloured progress bar is not a row of captions.
            light = cv2.inRange(hsv[y:y+h, x:x+w], (0, 0, 195), (179, 72, 255))
            inside = cv2.morphologyEx(band, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
            if cv2.countNonZero(inside & light) < .045 * w * h:
                continue
            pad = max(3, int(h * .12))
            return region[max(0, y-pad):y+h+pad, max(0, x-pad):x+w+pad]
    return None


def _subtitle_line_crops(frame: np.ndarray) -> list[np.ndarray]:
    """Locate one or two likely subtitle rows in the lower part of a frame."""
    height, width = frame.shape[:2]
    region_top = int(height * 0.55)
    region_bottom = min(height, int(height * 0.98))
    region = frame[region_top:region_bottom]
    if region.size == 0:
        return []

    outlined = _outlined_subtitle(frame)
    if outlined is not None:
        return [outlined]
    # A bright table covering the whole lower third is not a text line.
    mask = cv2.bitwise_not(cv2.inRange(region, (0, 0, 0), (69, 69, 69)))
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
        if not max(12, int(height * 0.012)) <= line_height <= height * .18:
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
    # A brightness mask alone collapses outlined white-on-white slides to
    # the same all-white key, even when every character has changed.
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (0, 73, 150), (179, 255, 255))
    if cv2.countNonZero(mask) < .04 * mask.size:
        mask = cv2.inRange(hsv, (0, 0, 70), (179, 255, 255))
    return cv2.resize(mask, (192, 32), interpolation=cv2.INTER_AREA) >= 110


def _signature_distance(left: np.ndarray, right: np.ndarray) -> float:
    changed = left != right
    overall = np.count_nonzero(changed) / left.size
    if overall < .003 or overall >= .1:
        return float(overall)
    # A one-digit change can affect under 1% of a long caption. Check short
    # vertical strips too, so a new number reaches OCR before text merging.
    strips = changed.reshape(left.shape[0], -1, 8)
    peak = np.count_nonzero(strips, axis=(0, 2)).max() / (left.shape[0] * 8)
    return float(max(overall, peak / 2))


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
        if line.timestamp - previous.timestamp > 4:
            merged.append(line)
            continue
        if line.text == previous.text:
            if line.score > previous.score:
                merged[-1] = OCRLine(previous.timestamp, line.text, line.score)
            continue

        similarity = SequenceMatcher(None, previous.text, line.text).ratio()
        if line.text.startswith(previous.text):
            if previous.text[-1].isdigit() and line.text[len(previous.text)].isdigit():
                merged.append(line)
            else:
                merged[-1] = OCRLine(previous.timestamp, line.text, line.score)
            continue
        if previous.text.startswith(line.text) and not re.search(r"[\d零一二三四五六七八九十两不无没别非勿未]", previous.text[len(line.text):]):
            continue
        critical = r"[\d零一二三四五六七八九十两不无没别非勿未]"
        if similarity >= 0.88 and re.findall(critical, previous.text) == re.findall(critical, line.text):
            if len(line.text) > len(previous.text) or line.score > previous.score:
                merged[-1] = OCRLine(previous.timestamp, line.text, line.score)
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

        self.engine = RapidOCR(params={
            "Global.log_level": "warning",
            "EngineConfig.onnxruntime.intra_op_num_threads": 3,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        })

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
        if len(text) < 2 or score < 0.65 or not any(c.isalnum() for c in text):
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
    signatures: list[np.ndarray] = []
    found: list[OCRLine] = []
    try:
        while True:
            if not capture.grab():
                break
            if frame_index % step != 0:
                frame_index += 1
                continue
            ok, frame = capture.retrieve()
            if not ok:
                frame_index += 1
                continue
            sampled_frames += 1
            timestamp = frame_index / fps
            report("ocr", timestamp, duration, "seconds")
            frame_index += 1
            crops = _subtitle_line_crops(frame)
            current = [_visual_signature(crop) for crop in crops]
            for crop, signature in zip(crops, current):
                if any(_signature_distance(signature, old) < change_threshold for old in signatures):
                    continue
                recognized = ocr.recognize_line(crop)
                ocr_frames += 1
                if recognized is not None:
                    found.append(
                        OCRLine(timestamp, recognized.text, recognized.score)
                    )
            # A repeated line after a gap or an intervening cue is real.
            signatures = current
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
