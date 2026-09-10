from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from script.config import Settings
from script.douyin_resolver import DouyinContentMeta
from script.pipeline import _process_video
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
