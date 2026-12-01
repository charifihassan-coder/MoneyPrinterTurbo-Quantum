"""FFmpeg-native rendering, xfade transitions, audio mastering (ducking/LUFS), and overlays."""

from __future__ import annotations

import os
import subprocess
import tempfile
from typing import Sequence

from loguru import logger
from PIL import Image, ImageDraw, ImageFont

from app.services import ass_subtitles
from app.utils import utils

_BT709_FILTER = (
    "scale=out_color_matrix=bt709:out_range=tv,"
    "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"
)

XFADE_TRANSITION_MAP: dict[str, str] = {
    "CrossDissolve": "fade",
    "WipeLeft": "wipeleft",
    "SmoothLeft": "smoothleft",
    "SmoothRight": "smoothright",
    "FlashWhite": "fadewhite",
}


def get_codec_quality_params(codec: str, *, faststart: bool = True) -> list[str]:
    """Return encoder-appropriate quality/rate-control parameters.

    Prevents Apple Silicon ``h264_videotoolbox`` from falling back to its
    extremely low default bitrate (~200 kbps) and adds ``+faststart`` for web/social playback.
    """
    params: list[str]
    if codec in ("h264_videotoolbox", "hevc_videotoolbox"):
        params = ["-q:v", "65", "-allow_sw", "1"]
        if codec == "hevc_videotoolbox":
            params.extend(["-tag:v", "hvc1"])
    elif codec == "libx264":
        params = ["-crf", "20", "-preset", "medium"]
    elif codec == "libx265":
        params = ["-crf", "23", "-preset", "medium", "-tag:v", "hvc1"]
    elif codec == "h264_nvenc":
        params = ["-rc", "vbr", "-cq", "21", "-preset", "p4"]
    elif codec == "h264_qsv":
        params = ["-global_quality", "22"]
    elif codec == "h264_amf":
        params = ["-rc", "cqp", "-qp_i", "21", "-qp_p", "22"]
    else:
        params = []

    if faststart:
        params.extend(["-movflags", "+faststart"])
    return params


def build_audio_mastering_filter(
    *,
    voice_volume: float = 1.0,
    bgm_volume: float = 0.2,
    duration: float = 10.0,
    has_bgm: bool = False,
    ducking_enabled: bool = True,
    loudnorm_enabled: bool = True,
    fade_in_seconds: float = 0.0,
    fade_out_seconds: float = 3.0,
    voice_input_idx: int = 1,
    bgm_input_idx: int = 2,
) -> tuple[str, str]:
    """Build an FFmpeg audio filtergraph for voice+BGM mixing, ducking, and EBU R128 loudness."""
    safe_voice_vol = max(0.0, float(voice_volume if voice_volume is not None else 1.0))
    safe_bgm_vol = max(0.0, float(bgm_volume if bgm_volume is not None else 0.0))
    safe_duration = max(0.1, float(duration))

    chains: list[str] = []
    voice_chain = f"[{voice_input_idx}:a]volume={safe_voice_vol:.3f},aformat=sample_rates=44100:channel_layouts=stereo"

    if has_bgm and safe_bgm_vol > 0:
        chains.append(f"{voice_chain},asplit=2[v_main][v_sc]")
        bgm_filters = [
            f"volume={safe_bgm_vol:.3f}",
            "aformat=sample_rates=44100:channel_layouts=stereo",
            f"atrim=0:{safe_duration:.3f}",
            "asetpts=PTS-STARTPTS",
        ]
        if fade_in_seconds and fade_in_seconds > 0:
            fi = min(float(fade_in_seconds), safe_duration * 0.4)
            bgm_filters.append(f"afade=t=in:st=0:d={fi:.2f}")
        if fade_out_seconds and fade_out_seconds > 0:
            fo = min(float(fade_out_seconds), safe_duration * 0.5)
            fade_start = max(0.0, safe_duration - fo)
            bgm_filters.append(f"afade=t=out:st={fade_start:.2f}:d={fo:.2f}")
        chains.append(f"[{bgm_input_idx}:a]{','.join(bgm_filters)}[bgm_pre]")

        if ducking_enabled:
            chains.append(
                "[bgm_pre][v_sc]sidechaincompress="
                "threshold=0.03:ratio=6:attack=25:release=300:makeup=1[bgm_duck]"
            )
            bgm_label = "[bgm_duck]"
        else:
            bgm_label = "[bgm_pre]"

        chains.append(
            f"[v_main]{bgm_label}amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a_mix]"
        )
        current_label = "[a_mix]"
    else:
        chains.append(f"{voice_chain}[a_voice]")
        current_label = "[a_voice]"

    post_filters: list[str] = []
    if loudnorm_enabled:
        post_filters.append("loudnorm=I=-14:TP=-1.0:LRA=11")
    post_filters.append("alimiter=limit=0.95")

    chains.append(f"{current_label}{','.join(post_filters)}[a_out]")
    return ";".join(chains), "[a_out]"


def render_hook_title_overlay_png(
    text: str,
    *,
    video_width: int,
    video_height: int,
    output_png_path: str,
    font_path: str | None = None,
    accent_color: str = "#FF3B5C",
) -> str:
    """Render a transparent full-frame PNG with a bold top/upper-third hook title banner."""
    canvas = Image.new("RGBA", (int(video_width), int(video_height)), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    font_size = max(32, int(video_width * 0.055))
    font = None
    if font_path and os.path.isfile(font_path):
        try:
            font = ImageFont.truetype(font_path, font_size)
        except OSError:
            font = None
    if font is None:
        font = ImageFont.load_default()

    # Word-wrap hook text to fit 82% of canvas width.
    max_text_w = int(video_width * 0.82)
    words = text.strip().split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_text_w or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    wrapped = "\n".join(lines[:3])

    bbox = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=10, align="center")
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    pad_x = max(28, int(font_size * 0.7))
    pad_y = max(20, int(font_size * 0.45))

    box_w = min(video_width - 40, text_w + pad_x * 2)
    box_h = text_h + pad_y * 2
    box_x = (video_width - box_w) // 2
    box_y = int(video_height * 0.14)

    draw.rounded_rectangle(
        [box_x, box_y, box_x + box_w, box_y + box_h],
        radius=20,
        fill=(12, 12, 16, 215),
        outline=accent_color,
        width=4,
    )
    text_x = box_x + (box_w - text_w) // 2
    text_y = box_y + (box_h - text_h) // 2 - bbox[1]
    draw.multiline_text(
        (text_x, text_y),
        wrapped,
        font=font,
        fill=(255, 255, 255, 255),
        spacing=10,
        align="center",
    )
    canvas.save(output_png_path, format="PNG")
    return output_png_path


def build_xfade_filtergraph(
    clip_durations: Sequence[float],
    *,
    transition: str = "fade",
    transition_duration: float = 0.5,
) -> tuple[str, str]:
    """Construct a chained FFmpeg ``xfade`` filtergraph for N video inputs."""
    if len(clip_durations) < 2:
        raise ValueError("xfade requires at least 2 clips")

    chains: list[str] = []
    # Normalize PTS and timebase on every input so xfade never drifts.
    for idx in range(len(clip_durations)):
        chains.append(f"[{idx}:v]settb=AVTB,fps=30,format=yuv420p[v{idx}]")

    prev_label = "[v0]"
    cumulative = float(clip_durations[0])
    for idx in range(1, len(clip_durations)):
        next_dur = float(clip_durations[idx])
        eff_dur = min(
            float(transition_duration),
            max(0.1, cumulative * 0.4),
            max(0.1, next_dur * 0.4),
        )
        offset = max(0.0, cumulative - eff_dur)
        out_label = f"[xf{idx}]"
        chains.append(
            f"{prev_label}[v{idx}]xfade=transition={transition}:duration={eff_dur:.3f}:offset={offset:.3f}{out_label}"
        )
        prev_label = out_label
        cumulative = offset + next_dur

    chains.append(f"{prev_label}{_BT709_FILTER}[vout]")
    return ";".join(chains), "[vout]"


def concat_clips_with_xfade(
    *,
    clip_files: Sequence[str],
    clip_durations: Sequence[float],
    output_file: str,
    transition_name: str,
    transition_duration: float = 0.5,
    codec: str = "libx264",
    threads: int = 2,
    max_duration: float | None = None,
) -> str:
    """Concatenate clips using native FFmpeg ``xfade`` transitions with codec fallback."""
    xfade_type = XFADE_TRANSITION_MAP.get(transition_name, "fade")
    filter_complex, out_label = build_xfade_filtergraph(
        clip_durations,
        transition=xfade_type,
        transition_duration=transition_duration,
    )
    ffmpeg_bin = utils.get_ffmpeg_binary()

    def _run(selected_codec: str, dest_path: str) -> None:
        cmd: list[str] = [ffmpeg_bin, "-nostdin", "-y"]
        for path in clip_files:
            cmd.extend(["-i", path])
        cmd.extend(
            [
                "-filter_complex",
                filter_complex,
                "-map",
                out_label,
                "-c:v",
                selected_codec,
                "-pix_fmt",
                "yuv420p",
                "-threads",
                str(threads or 2),
                *get_codec_quality_params(selected_codec, faststart=True),
            ]
        )
        if max_duration is not None and max_duration > 0:
            cmd.extend(["-t", f"{max_duration:.3f}"])
        cmd.append(dest_path)
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=600,
        )
        if res.returncode != 0:
            raise RuntimeError((res.stderr or res.stdout or "ffmpeg xfade failed").strip())

    output_dir = os.path.dirname(os.path.abspath(output_file))
    fd, staged = tempfile.mkstemp(prefix=".xfade-", suffix=".mp4", dir=output_dir)
    os.close(fd)
    try:
        try:
            _run(codec, staged)
            used_codec = codec
        except Exception as exc:
            if codec == "libx264":
                raise
            logger.warning(f"xfade with {codec} failed, falling back to libx264: {exc}")
            _run("libx264", staged)
            used_codec = "libx264"
        os.replace(staged, output_file)
        return used_codec
    finally:
        if os.path.exists(staged):
            try:
                os.remove(staged)
            except OSError:
                pass


def render_final_video_ffmpeg(
    *,
    video_path: str,
    audio_path: str,
    output_file: str,
    video_width: int,
    video_height: int,
    duration: float,
    codec: str = "libx264",
    threads: int = 2,
    audio_bitrate: str = "192k",
    voice_volume: float = 1.0,
    bgm_file: str = "",
    bgm_volume: float = 0.2,
    loop_bgm: bool = True,
    ducking_enabled: bool = True,
    loudnorm_enabled: bool = True,
    bgm_fade_in: float = 0.0,
    bgm_fade_out: float = 3.0,
    ass_path: str | None = None,
    fonts_dir: str | None = None,
    progress_bar_enabled: bool = False,
    progress_bar_color: str = "#FF3B5C",
    hook_title_text: str = "",
    hook_title_duration: float = 2.5,
    hook_font_path: str | None = None,
    watermark_path: str | None = None,
    watermark_position: str = "top_right",
    watermark_opacity: float = 0.65,
) -> tuple[str, bool]:
    """Single-pass FFmpeg final compositor with ASS subtitles, audio mastering, and overlays.

    Returns ``(used_codec, bgm_mix_succeeded)``. Uses ``-c:v copy`` when no video
    filters/overlays are active.
    """
    ffmpeg_bin = utils.get_ffmpeg_binary()
    output_dir = os.path.dirname(os.path.abspath(output_file))
    temp_files: list[str] = []

    has_bgm = bool(bgm_file and os.path.isfile(bgm_file) and (bgm_volume or 0) > 0)
    has_ass = bool(ass_path and os.path.isfile(ass_path))
    has_hook = bool((hook_title_text or "").strip())
    has_watermark = bool(watermark_path and os.path.isfile(watermark_path))
    needs_video_filter = has_ass or progress_bar_enabled or has_hook or has_watermark

    hook_png = ""
    if has_hook:
        fd, hook_png = tempfile.mkstemp(prefix=".hook-", suffix=".png", dir=output_dir)
        os.close(fd)
        temp_files.append(hook_png)
        render_hook_title_overlay_png(
            hook_title_text,
            video_width=video_width,
            video_height=video_height,
            output_png_path=hook_png,
            font_path=hook_font_path,
            accent_color=progress_bar_color or "#FF3B5C",
        )

    def _build_command(selected_codec: str, include_bgm: bool, dest_path: str) -> list[str]:
        cmd: list[str] = [ffmpeg_bin, "-nostdin", "-y", "-i", video_path, "-i", audio_path]
        next_idx = 2
        bgm_idx = -1
        if include_bgm:
            if loop_bgm:
                cmd.extend(["-stream_loop", "-1"])
            cmd.extend(["-i", bgm_file])
            bgm_idx = next_idx
            next_idx += 1

        hook_idx = -1
        if has_hook:
            cmd.extend(["-i", hook_png])
            hook_idx = next_idx
            next_idx += 1

        wm_idx = -1
        if has_watermark:
            cmd.extend(["-i", watermark_path])
            wm_idx = next_idx
            next_idx += 1

        audio_filter, audio_out = build_audio_mastering_filter(
            voice_volume=voice_volume,
            bgm_volume=bgm_volume,
            duration=duration,
            has_bgm=include_bgm,
            ducking_enabled=ducking_enabled,
            loudnorm_enabled=loudnorm_enabled,
            fade_in_seconds=bgm_fade_in,
            fade_out_seconds=bgm_fade_out,
            voice_input_idx=1,
            bgm_input_idx=bgm_idx,
        )

        filter_parts = [audio_filter]
        if needs_video_filter:
            v_label = "[0:v]"
            step = 0
            if has_ass:
                ass_escaped = ass_subtitles.escape_ffmpeg_filter_path(ass_path)
                ass_expr = f"ass='{ass_escaped}'"
                if fonts_dir and os.path.isdir(fonts_dir):
                    fonts_escaped = ass_subtitles.escape_ffmpeg_filter_path(fonts_dir)
                    ass_expr += f":fontsdir='{fonts_escaped}'"
                step += 1
                filter_parts.append(f"{v_label}{ass_expr}[v{step}]")
                v_label = f"[v{step}]"

            if progress_bar_enabled:
                safe_color = (progress_bar_color or "#FF3B5C").strip()
                if not safe_color.startswith("#") or len(safe_color) != 7:
                    safe_color = "#FF3B5C"
                bar_h = max(8, int(video_height * 0.007))
                safe_dur = max(0.1, float(duration))
                step += 1
                filter_parts.append(
                    f"{v_label}drawbox=x=0:y=ih-{bar_h}:w='iw*min(1,t/{safe_dur:.3f})':"
                    f"h={bar_h}:color={safe_color}@0.92:t=fill[v{step}]"
                )
                v_label = f"[v{step}]"

            if has_hook:
                hd = max(0.5, float(hook_title_duration))
                step += 1
                filter_parts.append(
                    f"[{hook_idx}:v]scale={int(video_width)}:{int(video_height)}[hook_s]"
                )
                filter_parts.append(
                    f"{v_label}[hook_s]overlay=0:0:eof_action=repeat:enable='between(t,0,{hd:.2f})'[v{step}]"
                )
                v_label = f"[v{step}]"

            if has_watermark:
                wm_w = max(64, int(video_width * 0.14))
                pad = max(20, int(video_width * 0.03))
                pos_map = {
                    "top_left": f"{pad}:{pad}",
                    "top_right": f"W-w-{pad}:{pad}",
                    "bottom_left": f"{pad}:H-h-{pad}",
                    "bottom_right": f"W-w-{pad}:H-h-{pad}",
                }
                xy = pos_map.get(watermark_position, pos_map["top_right"])
                alpha = max(0.05, min(1.0, float(watermark_opacity)))
                step += 1
                filter_parts.append(
                    f"[{wm_idx}:v]scale={wm_w}:-1,format=rgba,colorchannelmixer=aa={alpha:.2f}[wm_s]"
                )
                filter_parts.append(f"{v_label}[wm_s]overlay={xy}[v{step}]")
                v_label = f"[v{step}]"

            filter_parts.append(f"{v_label}{_BT709_FILTER}[vout]")
            cmd.extend(["-filter_complex", ";".join(filter_parts), "-map", "[vout]", "-map", audio_out])
            cmd.extend(
                [
                    "-c:v",
                    selected_codec,
                    "-pix_fmt",
                    "yuv420p",
                    "-threads",
                    str(threads or 2),
                    *get_codec_quality_params(selected_codec, faststart=True),
                ]
            )
        else:
            cmd.extend(["-filter_complex", ";".join(filter_parts), "-map", "0:v:0", "-map", audio_out])
            cmd.extend(["-c:v", "copy", "-movflags", "+faststart"])

        cmd.extend(
            [
                "-c:a",
                "aac",
                "-b:a",
                audio_bitrate,
                "-t",
                f"{max(0.1, float(duration)):.3f}",
                dest_path,
            ]
        )
        return cmd

    def _execute(selected_codec: str, include_bgm: bool, dest_path: str) -> None:
        cmd = _build_command(selected_codec, include_bgm, dest_path)
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=600,
        )
        if res.returncode != 0:
            raise RuntimeError((res.stderr or res.stdout or "ffmpeg final render failed").strip())

    fd, staged_output = tempfile.mkstemp(prefix=".final-ffmpeg-", suffix=".mp4", dir=output_dir)
    os.close(fd)
    temp_files.append(staged_output)

    bgm_succeeded = True
    try:
        try:
            _execute(codec, has_bgm, staged_output)
            used_codec = codec if needs_video_filter else "copy"
        except Exception as first_exc:
            # Always try software libx264 WITH BGM first when a hardware encoder fails
            # so a hardware encoder error never silently strips healthy background music.
            if needs_video_filter and codec != "libx264":
                logger.warning(
                    f"ffmpeg render failed with {codec}, retrying with libx264: {first_exc}"
                )
                try:
                    _execute("libx264", has_bgm, staged_output)
                    used_codec = "libx264"
                except Exception as sw_exc:
                    if not has_bgm:
                        raise sw_exc
                    logger.warning(
                        f"ffmpeg libx264 render failed with BGM, retrying without BGM: {sw_exc}"
                    )
                    _execute("libx264", False, staged_output)
                    bgm_succeeded = False
                    used_codec = "libx264"
            elif has_bgm:
                logger.warning(
                    f"ffmpeg render failed with BGM, retrying without BGM: {first_exc}"
                )
                _execute(codec, False, staged_output)
                bgm_succeeded = False
                used_codec = codec if needs_video_filter else "copy"
            else:
                raise

        if os.path.getsize(staged_output) == 0:
            raise RuntimeError("ffmpeg final render produced an empty output file")
        os.replace(staged_output, output_file)
        return used_codec, bgm_succeeded
    finally:
        for path in temp_files:
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass


def extract_thumbnail_frame(
    video_path: str,
    output_image_path: str,
    *,
    timestamp_seconds: float = 1.0,
    title_text: str = "",
    font_path: str | None = None,
) -> str:
    """Extract a sharp representative JPG cover/thumbnail from a rendered MP4."""
    ffmpeg_bin = utils.get_ffmpeg_binary()
    os.makedirs(os.path.dirname(os.path.abspath(output_image_path)), exist_ok=True)
    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-y",
        "-ss",
        f"{max(0.0, float(timestamp_seconds)):.2f}",
        "-i",
        video_path,
        "-frames:v",
        "1",
        "-q:v",
        "2",
        output_image_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0 or not os.path.isfile(output_image_path):
        # Retry at t=0 for ultra-short videos.
        cmd[4] = "0.00"
        res2 = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res2.returncode != 0 or not os.path.isfile(output_image_path):
            raise RuntimeError(
                (res2.stderr or res.stderr or "thumbnail extraction failed").strip()
            )

    if title_text and title_text.strip():
        with Image.open(output_image_path) as img:
            base = img.convert("RGBA")
            w, h = base.size
            overlay_path = output_image_path + ".overlay.png"
            try:
                render_hook_title_overlay_png(
                    title_text.strip(),
                    video_width=w,
                    video_height=h,
                    output_png_path=overlay_path,
                    font_path=font_path,
                )
                with Image.open(overlay_path) as ov:
                    composed = Image.alpha_composite(base, ov).convert("RGB")
                composed.save(output_image_path, format="JPEG", quality=92)
            finally:
                if os.path.exists(overlay_path):
                    os.remove(overlay_path)

    return output_image_path
