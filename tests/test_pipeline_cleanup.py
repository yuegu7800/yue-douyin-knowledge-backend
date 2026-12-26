from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from script.config import Settings
from script.douyin_resolver import DouyinContentMeta
from script.pipeline import _process_image_note, _process_video
from script.ocr_extractor import OCRLine, OCRResult
from script.transcriber import TranscriptResult


def _fake_download(url: str, dest: Path) -> Path:
    dest.write_bytes(b"video")
    return dest


def _fake_extract(video_path: Path, audio_path: Path, **kwargs) -> Path:
    audio_path.write_bytes(b"audio")
    return audio_path


def _fake_transcribe(audio_path: Path, **kwargs) -> TranscriptResult:
    return TranscriptResult(
        text="测试转写",
        segments=[{"start": 0.0, "end": 1.0, "text": "测试转写"}],
    )


class MediaCleanupTests(unittest.TestCase):
    def test_sparse_titles_do_not_replace_a_long_talk_in_auto_mode(self):
        captions = OCRResult(
            text="第一句完整字幕\n第二句完整字幕",
            lines=[OCRLine(1.0, "第一句完整字幕", .99), OCRLine(2.0, "第二句完整字幕", .99)],
            sampled_frames=7200, ocr_frames=2, duration_seconds=2.4,
        )
        for mode, expected in (("auto", "asr"), ("ocr", "video_ocr")):
            with (
                tempfile.TemporaryDirectory() as root,
                patch("script.pipeline.download_file", side_effect=_fake_download),
                patch("script.pipeline.extract_video_subtitles", return_value=captions),
                patch("script.pipeline.extract_audio", side_effect=_fake_extract),
                patch("script.pipeline.transcribe_audio", side_effect=_fake_transcribe) as voice,
            ):
                _process_video(self.meta, Path(root), Settings(output_dir=Path(root), transcription_mode=mode))
                metadata = json.loads((Path(root) / "meta.json").read_text(encoding="utf-8"))
                self.assertEqual(metadata["transcript_source"], expected)
                self.assertEqual(voice.call_count, int(mode == "auto"))

    def setUp(self) -> None:
        self.meta = DouyinContentMeta(
            aweme_id="123",
            title="title",
            author="author",
            source_url="https://www.douyin.com/video/123",
            download_url="https://media/video.mp4",
        )

    @patch("script.pipeline.transcribe_audio", side_effect=_fake_transcribe)
    @patch("script.pipeline.extract_audio", side_effect=_fake_extract)
    @patch("script.pipeline.download_file", side_effect=_fake_download)
    def test_prior_explicit_exports_are_not_owned_by_the_current_run(self, *_mocks) -> None:
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            previously_saved = ("video.mp4", "audio.wav", "download_url.txt")
            for name in previously_saved:
                (directory / name).write_bytes(b"user export")
            _process_video(self.meta, directory, Settings(output_dir=directory, transcription_mode="asr"))
            for name in previously_saved:
                self.assertEqual((directory / name).read_bytes(), b"user export")
            self.assertFalse(any(directory.glob(".media-*")))

    @patch("script.pipeline.LocalOCREngine")
    @patch("script.pipeline.download_file", side_effect=_fake_download)
    def test_carousel_ignores_unrelated_files_and_preserves_page_attribution(self, _download, ocr):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            self.meta.content_type = "image"
            self.meta.image_urls = ["1.jpg", "2.png", "3.webp"]
            self.meta.title = "重复的页眉"
            (directory / "images").mkdir()
            (directory / "images" / "02.jpg").write_bytes(b"old export")
            (directory / "images" / "01.jpg").touch()
            repeated = OCRLine(timestamp=0.0, text=self.meta.title, score=0.9)
            ocr.return_value.recognize_image.side_effect = [
                [repeated], ValueError("bad page"), [repeated, OCRLine(0, "最后一页", 0.98)]
            ]
            _process_image_note(self.meta, directory, Settings(output_dir=directory))
            data = json.loads((directory / "transcript_segments.json").read_text(encoding="utf-8"))
            self.assertEqual(data["source_details"]["image_files"], ["01.jpg", "02.png", "03.webp"])
            self.assertEqual([row["image_index"] for row in data["segments"]], [1, 3, 3])
            self.assertEqual(data["full_text"], "重复的页眉\n重复的页眉\n最后一页")
            self.assertEqual((directory / "images" / "02.jpg").read_bytes(), b"old export")
            self.assertEqual((directory / "images" / "01.jpg").read_bytes(), b"video")

    @patch("script.pipeline.transcribe_audio", side_effect=_fake_transcribe)
    @patch("script.pipeline.extract_audio", side_effect=_fake_extract)
    @patch("script.pipeline.download_file", side_effect=_fake_download)
    def test_default_removes_temporary_media(self, *_mocks) -> None:
        with tempfile.TemporaryDirectory() as root:
            out_dir = Path(root) / "output"
            out_dir.mkdir()
            _process_video(
                self.meta,
                out_dir,
                Settings(output_dir=Path(root), transcription_mode="asr"),
            )

            self.assertTrue((out_dir / "transcript.txt").is_file())
            self.assertTrue((out_dir / "transcript_segments.json").is_file())
            self.assertTrue((out_dir / "meta.json").is_file())
            self.assertFalse((out_dir / "video.mp4").exists())
            self.assertFalse((out_dir / "audio.wav").exists())
            self.assertFalse((out_dir / "download_url.txt").exists())
            self.assertFalse(any(out_dir.glob(".media-*")))
            metadata = json.loads(
                (out_dir / "meta.json").read_text(encoding="utf-8")
            )
            self.assertNotIn("video", metadata["files"])
            self.assertNotIn("audio", metadata["files"])

    @patch("script.pipeline.transcribe_audio", side_effect=_fake_transcribe)
    @patch("script.pipeline.extract_audio", side_effect=_fake_extract)
    @patch("script.pipeline.download_file", side_effect=_fake_download)
    def test_keep_media_preserves_debug_artifacts(self, *_mocks) -> None:
        with tempfile.TemporaryDirectory() as root:
            out_dir = Path(root) / "output"
            out_dir.mkdir()
            settings = Settings(
                output_dir=Path(root),
                keep_media=True,
                transcription_mode="asr",
            )
            _process_video(self.meta, out_dir, settings)

            self.assertTrue((out_dir / "video.mp4").is_file())
            self.assertTrue((out_dir / "audio.wav").is_file())
            self.assertTrue((out_dir / "download_url.txt").is_file())

    @patch("script.pipeline.download_file", side_effect=_fake_download)
    def test_video_only_keeps_video_for_compatibility(self, _mock) -> None:
        with tempfile.TemporaryDirectory() as root:
            out_dir = Path(root) / "output"
            out_dir.mkdir()
            settings = Settings(output_dir=Path(root), skip_transcribe=True)
            _process_video(self.meta, out_dir, settings)

            self.assertTrue((out_dir / "video.mp4").is_file())
            self.assertTrue((out_dir / "download_url.txt").is_file())

    @patch("script.pipeline.transcribe_audio")
    @patch("script.pipeline.extract_video_subtitles")
    @patch("script.pipeline.download_file", side_effect=_fake_download)
    def test_auto_mode_uses_sufficient_ocr_without_asr(
        self,
        _download,
        extract_subtitles,
        transcribe,
    ) -> None:
        extract_subtitles.return_value = OCRResult(
            text="第一句完整字幕\n第二句完整字幕",
            lines=[
                OCRLine(1.0, "第一句完整字幕", 0.99),
                OCRLine(2.0, "第二句完整字幕", 0.99),
            ],
            sampled_frames=4,
            ocr_frames=2,
            duration_seconds=0.2,
        )
        with tempfile.TemporaryDirectory() as root:
            out_dir = Path(root) / "output"
            out_dir.mkdir()
            _process_video(self.meta, out_dir, Settings(output_dir=Path(root)))

            metadata = json.loads(
                (out_dir / "meta.json").read_text(encoding="utf-8")
            )
            self.assertEqual(metadata["transcript_source"], "video_ocr")
            self.assertTrue((out_dir / "transcript_ocr.txt").is_file())
            self.assertFalse((out_dir / "transcript_asr.txt").exists())
            transcribe.assert_not_called()


if __name__ == "__main__":
    unittest.main()
