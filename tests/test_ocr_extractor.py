import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

from script.ocr_extractor import (
    OCRLine, LocalOCREngine, _active_runs, _subtitle_line_crops, _visual_signature,
    _signature_distance, extract_video_subtitles, merge_ocr_lines,
)


def slide(word, color=(143, 78, 251)):
    image = np.full((720, 1280, 3), 255, dtype=np.uint8)
    for x in range(60, 1280, 200):
        cv2.line(image, (x, 0), (x, 719), (82, 82, 82))
    cv2.putText(image, "STATIC TABLE", (418, 500), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (16, 16, 16), 4)
    if word:
        width = cv2.getTextSize(word, cv2.FONT_HERSHEY_DUPLEX, 1.4, 6)[0][0]
        xy = ((1280-width)//2, 635)
        glyphs = np.zeros(image.shape[:2], np.uint8)
        cv2.putText(glyphs, word, xy, cv2.FONT_HERSHEY_SIMPLEX, 1.4, 255, 2)
        image[cv2.dilate(glyphs, np.ones((7, 7), np.uint8)) > 0] = color
        image[glyphs > 0] = (246, 237, 255)
    return image


class OCRExtractorTests(unittest.TestCase):
    def test_outline_over_bright_table_multiple_hues_and_changed_text(self):
        self.assertEqual(_subtitle_line_crops(slide("")), [])
        for color in ((143, 78, 251), (246, 118, 60), (55, 72, 247)):
            first, second = [_subtitle_line_crops(slide(word, color)) for word in ("POISON 10", "POWER 20")]
            self.assertEqual((len(first), len(second)), (1, 1))
            self.assertLess(first[0].shape[0], 75)
            self.assertLess(first[0].shape[1], 410)
            self.assertGreater(_signature_distance(_visual_signature(first[0]), _visual_signature(second[0])), .045)

    def test_white_on_black_and_no_caption(self):
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        self.assertEqual(_subtitle_line_crops(frame), [])
        cv2.putText(frame, "NORMAL", (216, 426), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (255, 255, 255), 2)
        self.assertEqual(len(_subtitle_line_crops(frame)), 1)

    def test_changed_digit_reaches_recognizer_even_on_long_captions(self):
        for a, b in (("POISON 10", "POISON 11"), ("POWER 10", "POWER 30"),
                     ("POISON LAYERS 10", "POISON LAYERS 18")):
            with self.subTest(a=a, b=b):
                first, second = (_visual_signature(_subtitle_line_crops(slide(s))[0]) for s in (a, b))
                self.assertGreaterEqual(_signature_distance(first, second), .045)
                self.assertEqual(_signature_distance(first, first.copy()), 0)
                noisy = first.copy()
                noisy[12:14, 70:73] = ~noisy[12:14, 70:73]
                self.assertLess(_signature_distance(first, noisy), .045)

    def test_duplicate_prefix_may_be_a_different_number(self):
        cues = merge_ocr_lines([OCRLine(0, "伤害1", .99), OCRLine(.5, "伤害10", .99)])
        self.assertEqual([c.text for c in cues], ["伤害1", "伤害10"])

    def test_visual_debounce_retains_a_repeated_phrase_after_another_line(self):
        frames = [slide(s) for s in ("POISON 10", "POISON 10", "POWER 20", "POISON 10")]
        capture = Mock()
        capture.isOpened.return_value = True
        capture.get.side_effect = [2, len(frames)]
        capture.grab.side_effect = [True] * len(frames) + [False]
        capture.retrieve.side_effect = [(True, image) for image in frames]
        engine = Mock()
        engine.recognize_line.side_effect = [OCRLine(0, value, .99) for value in ("先上毒", "再防御", "先上毒")]
        with patch("script.ocr_extractor.cv2.VideoCapture", return_value=capture):
            result = extract_video_subtitles(Path("test.mp4"), engine=engine)
        self.assertEqual(result.sampled_frames, 4)
        self.assertEqual(result.ocr_frames, 3)
        self.assertEqual([s.timestamp for s in result.lines], [0, 1, 1.5])
        self.assertEqual(result.text.splitlines(), ["先上毒", "再防御", "先上毒"])
        capture.release.assert_called_once()

    def test_line_rejects_punctuation_without_loading_a_model(self):
        engine = LocalOCREngine.__new__(LocalOCREngine)
        engine.engine = Mock(return_value=SimpleNamespace(txts=["！:::"], scores=[.98]))
        self.assertIsNone(engine.recognize_line(slide("")))

    def test_similar_but_important_changes_and_later_repetition_are_not_merged(self):
        texts = ["回合开始可以获得12层中毒", "回合开始可以获得13层中毒",
                 "回合开始不可以获得13层中毒", "结算毒伤", "结算毒伤"]
        cues = merge_ocr_lines(OCRLine(t, text, .99) for t, text in zip((0, 1, 2, 3, 10), texts))
        self.assertEqual([c.text for c in cues], texts)

    def test_active_runs_bridges_small_gaps(self):
        flags = __import__("numpy").array(
            [False, True, True, False, True, False, False, False, True]
        )
        self.assertEqual(_active_runs(flags, max_gap=1), [(1, 5), (8, 9)])

    def test_merge_removes_duplicates_and_keeps_longer_karaoke_line(self):
        lines = merge_ocr_lines(
            [
                OCRLine(1.0, "我只是", 0.98),
                OCRLine(1.5, "我只是在表达", 0.97),
                OCRLine(2.0, "我只是在表达", 0.99),
                OCRLine(4.0, "下一句话", 0.96),
            ]
        )
        self.assertEqual([line.text for line in lines], ["我只是在表达", "下一句话"])
        self.assertEqual(lines[0].timestamp, 1.0)

    def test_merge_joins_rolling_overlap(self):
        lines = merge_ocr_lines(
            [
                OCRLine(1.0, "当对方说我累了", 0.98),
                OCRLine(3.0, "我累了不要只说休息", 0.97),
            ]
        )
        self.assertEqual(lines[0].text, "当对方说我累了不要只说休息")


if __name__ == "__main__":
    unittest.main()
