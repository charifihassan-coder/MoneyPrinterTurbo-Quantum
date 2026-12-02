"""Phase 2 tests: ASS karaoke, safe zones, FFmpeg audio mastering, xfade, blur_pad, Ken Burns, and Apple Silicon E2E."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from app.models.schema import (
    ImageMotion,
    VideoAspect,
    VideoFitMode,
    VideoParams,
)
from app.services import ass_subtitles, ffmpeg_pipeline, video as vd
from app.utils import utils


class TestAssSubtitles(unittest.TestCase):
    def test_hex_to_ass_color_conversion(self):
        self.assertEqual(ass_subtitles.hex_to_ass_color("#FFE600"), "&H0000E6FF")
        self.assertEqual(ass_subtitles.hex_to_ass_color("#112233", alpha=128), "&H80332211")
        self.assertEqual(ass_subtitles.hex_to_ass_color("#FFF"), "&H00FFFFFF")

    def test_safe_zone_layouts_protect_bottom_and_right_ui(self):
        align, ml, mr, mv = ass_subtitles.resolve_safe_zone_layout("tiktok_safe", 1080, 1920)
        self.assertEqual(align, 2)
        self.assertGreater(mr, ml)
        self.assertGreaterEqual(mv, int(1920 * 0.25))

        _, _, mr_r, mv_r = ass_subtitles.resolve_safe_zone_layout("reels_safe", 1080, 1920)
        _, _, mr_s, mv_s = ass_subtitles.resolve_safe_zone_layout("shorts_safe", 1080, 1920)
        self.assertGreater(mr_r, 100)
        self.assertGreater(mv_r, 400)
        self.assertGreater(mr_s, 100)
        self.assertGreater(mv_s, 400)

    def test_karaoke_grouping_and_active_word_highlight(self):
        cues = [
            ass_subtitles.SubtitleCue(0.0, 0.4, "Voici"),
            ass_subtitles.SubtitleCue(0.4, 0.8, "trois"),
            ass_subtitles.SubtitleCue(0.8, 1.2, "astuces."),
            ass_subtitles.SubtitleCue(1.3, 1.8, "Incroyables"),
            ass_subtitles.SubtitleCue(1.8, 2.3, "maintenant"),
        ]
        groups = ass_subtitles.group_cues_for_karaoke(cues, max_words_per_group=4)
        self.assertEqual(len(groups), 2)
        self.assertEqual([w.text for w in groups[0]], ["Voici", "trois", "astuces."])
        self.assertEqual([w.text for w in groups[1]], ["Incroyables", "maintenant"])

        ass_text = ass_subtitles.generate_ass_content(
            cues,
            video_width=1080,
            video_height=1920,
            display_mode="karaoke",
            animation="pop_spring",
            highlight_color="#FFE600",
            uppercase=True,
            subtitle_position="tiktok_safe",
        )
        self.assertIn("[V4+ Styles]", ass_text)
        self.assertIn("&H0000E6FF", ass_text)
        self.assertIn("VOICI", ass_text)
        self.assertIn("INCROYABLES", ass_text)


class TestFfmpegPipelineHelpers(unittest.TestCase):
    def test_codec_quality_params_cover_videotoolbox_and_faststart(self):
        vt = ffmpeg_pipeline.get_codec_quality_params("h264_videotoolbox")
        self.assertIn("-q:v", vt)
        self.assertIn("-allow_sw", vt)
        self.assertIn("+faststart", vt)

        x264 = ffmpeg_pipeline.get_codec_quality_params("libx264")
        self.assertIn("-crf", x264)
        self.assertIn("+faststart", x264)

    def test_audio_mastering_filter_includes_ducking_loudnorm_and_limiter(self):
        graph, out_label = ffmpeg_pipeline.build_audio_mastering_filter(
            voice_volume=1.0,
            bgm_volume=0.25,
            duration=12.0,
            has_bgm=True,
            ducking_enabled=True,
            loudnorm_enabled=True,
            fade_in_seconds=1.0,
            fade_out_seconds=2.5,
        )
        self.assertEqual(out_label, "[a_out]")
        self.assertIn("sidechaincompress", graph)
        self.assertIn("loudnorm=I=-14", graph)
        self.assertIn("alimiter=limit=0.95", graph)
        self.assertIn("afade=t=in", graph)
        self.assertIn("afade=t=out", graph)

    def test_xfade_filtergraph_chains_three_clips(self):
        graph, out_label = ffmpeg_pipeline.build_xfade_filtergraph(
            [3.0, 3.0, 3.0], transition="fade", transition_duration=0.5
        )
        self.assertEqual(out_label, "[vout]")
        self.assertEqual(graph.count("xfade=transition=fade"), 2)

    def test_video_aspect_4_5_resolution(self):
        self.assertEqual(VideoAspect.instagram_portrait.to_resolution(), (1080, 1350))

    def test_auto_codec_detects_videotoolbox_on_macos(self):
        if sys.platform == "darwin":
            resolved = vd._get_effective_video_codec("auto")
            self.assertEqual(resolved, "h264_videotoolbox")


class TestBlurPadAndKenBurns(unittest.TestCase):
    def test_blur_pad_fits_landscape_into_portrait(self):
        from moviepy import ColorClip

        src = ColorClip(size=(640, 360), color=(30, 140, 220), duration=0.2)
        try:
            fitted = vd._fit_clip_to_canvas(
                src,
                target_width=360,
                target_height=640,
                fit_mode=VideoFitMode.blur_pad,
            )
            self.assertEqual(tuple(fitted.size), (360, 640))
            frame = fitted.get_frame(0)
            self.assertEqual(frame.shape, (640, 360, 3))
            # Center pixel should preserve foreground blue-ish color.
            center_rgb = frame[320, 180]
            self.assertGreater(int(center_rgb[2]), 180)
        finally:
            vd.close_clip(src)

    def test_render_image_zoom_video_caches_real_mp4_and_supports_pan(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            img_path = os.path.join(tmpdir, "scene.png")
            Image.new("RGB", (320, 320), (80, 120, 200)).save(img_path)

            first = vd.render_image_zoom_video(
                img_path, clip_duration=1, image_motion=ImageMotion.pan_left
            )
            self.assertTrue(os.path.isfile(first))
            self.assertGreater(os.path.getsize(first), 1024)

            # Second call with same inputs and reuse_cached=True must hit the MP4 cache without re-encoding.
            with patch.object(
                vd, "_write_videofile_with_codec_fallback", side_effect=AssertionError("should hit cache")
            ):
                second = vd.render_image_zoom_video(
                    img_path,
                    clip_duration=1,
                    image_motion=ImageMotion.pan_left,
                    reuse_cached=True,
                )
            self.assertEqual(first, second)


class TestEndToEndFFmpegAppleSiliconRender(unittest.TestCase):
    def test_full_e2e_xfade_ass_karaoke_ducking_loudnorm_and_thumbnail(self):
        ffmpeg_bin = utils.get_ffmpeg_binary()
        with tempfile.TemporaryDirectory() as tmpdir:
            clip_a = os.path.join(tmpdir, "a.mp4")
            clip_b = os.path.join(tmpdir, "b.mp4")
            combined = os.path.join(tmpdir, "combined.mp4")
            voice_wav = os.path.join(tmpdir, "voice.wav")
            bgm_wav = os.path.join(tmpdir, "bgm.wav")
            srt_path = os.path.join(tmpdir, "sub.srt")
            final_mp4 = os.path.join(tmpdir, "final.mp4")
            thumb_jpg = os.path.join(tmpdir, "cover.jpg")

            # Generate two synthetic 540x960 clips + voice + BGM using bundled FFmpeg.
            for path, color in ((clip_a, "0x1E3A5F"), (clip_b, "0x3B1F47")):
                subprocess.run(
                    [
                        ffmpeg_bin, "-nostdin", "-y",
                        "-f", "lavfi", "-i", f"color=c={color}:s=540x960:r=30:d=1.6",
                        "-vf", vd._BT709_VIDEO_FILTER,
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", path,
                    ],
                    check=True, capture_output=True,
                )
            subprocess.run(
                [
                    ffmpeg_bin, "-nostdin", "-y",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2.4",
                    "-ar", "44100", "-ac", "2", voice_wav,
                ],
                check=True, capture_output=True,
            )
            subprocess.run(
                [
                    ffmpeg_bin, "-nostdin", "-y",
                    "-f", "lavfi", "-i", "sine=frequency=220:duration=3.0",
                    "-ar", "44100", "-ac", "2", bgm_wav,
                ],
                check=True, capture_output=True,
            )

            Path(srt_path).write_text(
                "1\n00:00:00,000 --> 00:00:00,700\nBoostez\n\n"
                "2\n00:00:00,700 --> 00:00:01,500\nvos vidéos\n\n"
                "3\n00:00:01,500 --> 00:00:02,300\navec l'IA\n",
                encoding="utf-8",
            )

            # 1) xfade cross-dissolve concat
            codec = vd._get_effective_video_codec("auto")
            ffmpeg_pipeline.concat_clips_with_xfade(
                clip_files=[clip_a, clip_b],
                clip_durations=[1.6, 1.6],
                output_file=combined,
                transition_name="CrossDissolve",
                transition_duration=0.4,
                codec=codec,
                threads=2,
                max_duration=2.4,
            )
            self.assertTrue(os.path.isfile(combined))

            # 2) Full final FFmpeg render: ASS karaoke + TikTok safe zone + ducking + loudnorm + progress bar + hook card
            params = VideoParams(
                video_subject="Test E2E",
                video_aspect=VideoAspect.portrait,
                subtitle_enabled=True,
                subtitle_display_mode="karaoke",
                subtitle_animation="pop_spring",
                subtitle_position="tiktok_safe",
                subtitle_render_engine="ass",
                font_name="BeVietnamPro-Bold.ttf",
                font_size=52,
                stroke_width=2.0,
                audio_ducking_enabled=True,
                audio_loudnorm_enabled=True,
                bgm_type="custom",
                bgm_volume=0.25,
                bgm_fade_in_seconds=0.3,
                bgm_fade_out_seconds=0.5,
                progress_bar_enabled=True,
                hook_title_text="3 Secrets IA",
                hook_title_duration=1.2,
            )
            with patch.dict(vd.config.app, {"video_codec": "auto"}):
                bgm_ok = vd.generate_video(
                    video_path=combined,
                    audio_path=voice_wav,
                    subtitle_path=srt_path,
                    output_file=final_mp4,
                    params=params,
                    bgm_file_override=bgm_wav,
                )

            self.assertTrue(bgm_ok)
            self.assertTrue(os.path.isfile(final_mp4))
            self.assertGreater(os.path.getsize(final_mp4), 10_000)

            # Verify faststart (moov atom precedes mdat atom) & BT.709 color tags.
            raw = Path(final_mp4).read_bytes()
            self.assertLess(raw.find(b"moov"), raw.find(b"mdat"))
            probe = subprocess.run(
                [ffmpeg_bin, "-hide_banner", "-i", final_mp4],
                capture_output=True, text=True,
            )
            self.assertIn("bt709", probe.stderr)
            self.assertIn("Audio: aac", probe.stderr)

            # 3) Extract cover thumbnail with title overlay.
            ffmpeg_pipeline.extract_thumbnail_frame(
                final_mp4,
                thumb_jpg,
                timestamp_seconds=0.5,
                title_text="3 Secrets IA",
                font_path=os.path.join(utils.font_dir(), "BeVietnamPro-Bold.ttf"),
            )
            self.assertTrue(os.path.isfile(thumb_jpg))
            with Image.open(thumb_jpg) as img:
                self.assertEqual(img.size, (540, 960))


if __name__ == "__main__":
    unittest.main()
