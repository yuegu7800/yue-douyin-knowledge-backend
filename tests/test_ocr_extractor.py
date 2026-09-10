import unittest

from script.ocr_extractor import OCRLine, _active_runs, merge_ocr_lines


class OCRExtractorTests(unittest.TestCase):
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
