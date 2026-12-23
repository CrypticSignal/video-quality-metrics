"""Optional ways of creating a shorter reference video, so that the program runs faster."""

import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from fractions import Fraction
from pathlib import Path

from utils import exit_program, format_si, line, log
from video_info import get_duration, get_hdr_format, get_video_stream, probe

# Pixel formats that FFmpeg's built-in UtVideo encoder supports losslessly.
UTVIDEO_PIXEL_FORMATS = {"yuv420p", "yuv422p", "yuv444p", "gbrp", "gbrap"}
UTVIDEO_COLOR_SPACES = {None, "bt709", "bt470bg", "smpte170m"}
UTVIDEO_CODEC_OPTIONS = ["-c:V", "utvideo"]
FFV1_CODEC_OPTIONS = ["-c:V", "ffv1", "-level", "3", "-coder", "0", "-slices", "16"]

# Conservative lossless compression ratios relative to raw uncompressed frames (accounts for
# live-action footage with grain, which compresses less than clean animation).
CODEC_COMPRESSION_RATIOS = {
    "utvideo": 0.50,
    "ffv1": 0.25,
}
# Peak temporary usage during overview creation is ~2x the final file size because individual
# clips exist on disk while being concatenated into Overview_Video.mkv.
OVERVIEW_PEAK_SPACE_MULTIPLIER = 2
# Fall back from UtVideo to FFV1 if estimated peak UtVideo usage exceeds this share of free space.
UTVIDEO_MAX_FREE_SPACE_FRACTION = 0.50


def _bytes_per_pixel(pix_fmt: str | None) -> float:
    """Return approximate uncompressed bytes per pixel for a pixel format."""
    if not pix_fmt:
        return 1.5
    if pix_fmt.startswith(("gbrap", "rgba", "bgra", "argb", "abgr")):
        base = 4.0
    elif pix_fmt.startswith(("yuv444", "yuvj444", "gbrp", "rgb24", "bgr24")):
        base = 3.0
    elif pix_fmt.startswith(("yuv422", "yuvj422")):
        base = 2.0
    else:
        base = 1.5

    if "16" in pix_fmt:
        return base * 2.0
    if "12" in pix_fmt:
        return base * 1.5
    if "10" in pix_fmt:
        return base * 1.25
    return base


def _parse_fps(video_stream: dict) -> float:
    """Return the stream's frame rate as a float, falling back to 30.0 if unavailable."""
    for key in ("avg_frame_rate", "r_frame_rate"):
        raw = video_stream.get(key)
        if not raw or raw == "0/0":
            continue
        try:
            fraction = Fraction(raw)
        except (ValueError, ZeroDivisionError):
            continue
        if fraction > 0:
            return float(fraction)
    return 30.0


def estimate_overview_size_bytes(
    info: dict, overview_seconds: float, codec: str = "utvideo"
) -> int | None:
    """Conservatively estimate the final Overview_Video.mkv size in bytes for a lossless codec."""
    video_stream = get_video_stream(info) or {}
    width = video_stream.get("width") or 0
    height = video_stream.get("height") or 0
    if width <= 0 or height <= 0 or overview_seconds <= 0:
        return None
    bpp = _bytes_per_pixel(video_stream.get("pix_fmt"))
    fps = _parse_fps(video_stream)
    ratio = CODEC_COMPRESSION_RATIOS.get(codec, CODEC_COMPRESSION_RATIOS["utvideo"])
    return int(width * height * bpp * fps * overview_seconds * ratio)


def run_ffmpeg_quietly(options: list[str]) -> None:
    """Run FFmpeg with the options, showing only its progress and errors. Exit if it fails."""
    try:
        subprocess.run(["ffmpeg", "-loglevel", "error", "-stats", "-y", *options], check=True)
    except subprocess.CalledProcessError:
        exit_program("FFmpeg failed. Its error message is above.")


def overview_codec_options(
    info: dict,
    overview_seconds: float | None = None,
    free_disk_bytes: int | None = None,
) -> list[str]:
    """Return fast lossless FFmpeg video encoder options suitable for Overview Mode clips.

    Uses UtVideo for standard 8-bit SDR pixel formats (much faster to encode and decode than FFV1,
    which speeds up both overview creation and every subsequent transcode/libvmaf pass), and falls
    back to multithreaded FFV1 for 10-bit/12-bit, HDR, full-range, odd-dimension inputs, or when
    estimated peak UtVideo disk usage exceeds half of available free space.
    """
    video_stream = get_video_stream(info) or {}
    pix_fmt = video_stream.get("pix_fmt")
    width = video_stream.get("width") or 0
    height = video_stream.get("height") or 0
    color_space = video_stream.get("color_space")
    color_range = video_stream.get("color_range")
    utvideo_compatible = (
        pix_fmt in UTVIDEO_PIXEL_FORMATS
        and width > 0
        and height > 0
        and width % 2 == 0
        and height % 2 == 0
        and get_hdr_format(info) is None
        and color_space in UTVIDEO_COLOR_SPACES
        and color_range != "pc"
    )
    if not utvideo_compatible:
        # FFV1 is lossless for virtually all pixel formats (including 10-bit/12-bit HDR and RGB).
        # Level 3 with 16 slices enables multithreading, and Golomb-Rice (-coder 0) is faster to
        # encode and decode than the default range coder.
        return list(FFV1_CODEC_OPTIONS)

    if overview_seconds is not None and free_disk_bytes is not None:
        estimated_utvideo = estimate_overview_size_bytes(info, overview_seconds, "utvideo")
        if estimated_utvideo is not None:
            peak_utvideo = estimated_utvideo * OVERVIEW_PEAK_SPACE_MULTIPLIER
            if peak_utvideo > free_disk_bytes * UTVIDEO_MAX_FREE_SPACE_FRACTION:
                log.info(
                    f"Estimated UtVideo overview disk usage (~{format_si(estimated_utvideo, 'B', 1)}, "
                    f"~{format_si(peak_utvideo, 'B', 1)} peak) is large relative to available disk "
                    f"space ({format_si(free_disk_bytes, 'B', 1)}). Using FFV1 instead to save space."
                )
                return list(FFV1_CODEC_OPTIONS)

    return list(UTVIDEO_CODEC_OPTIONS)


def cut_video(
    video_path: str, output_folder: Path, length: float, skip_existing: bool = False
) -> Path:
    """Losslessly create a copy of the video that is just the first `length` seconds."""
    # :g shows e.g. 10.0 as "10" and 2.5 as "2.5".
    output_path = output_folder / f"{Path(video_path).stem} [{length:g}s].mkv"
    if (
        skip_existing
        and output_path.exists()
        and output_path.stat().st_mtime >= Path(video_path).stat().st_mtime
    ):
        log.info(f"{output_path} exists. Skipping reference video cut.")
        return output_path

    tmp_path = output_path.with_name(f"{output_path.stem}.tmp{output_path.suffix}")
    log.info(f"Cutting the video to a length of {length:g} seconds...")
    try:
        run_ffmpeg_quietly(
            [
                "-i",
                video_path,
                "-t",
                str(length),
                # Only the video and audio, because MKV can't hold some streams that MP4/MOV can,
                # e.g. timecode (tmcd) tracks.
                "-map",
                "0:V:0",
                "-map",
                "0:a?",
                "-c",
                "copy",
                str(tmp_path),
            ]
        )
        tmp_path.replace(output_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise

    log.info("Done!")
    return output_path


def _overview_matches(
    overview_video: Path, settings_path: Path, video_path: str, expected: dict
) -> bool:
    """Return whether an existing overview video is up to date and matches the current settings."""
    if not overview_video.exists() or not settings_path.exists():
        return False
    if overview_video.stat().st_mtime < Path(video_path).stat().st_mtime:
        return False
    try:
        return json.loads(settings_path.read_text(encoding="utf-8")) == expected
    except (OSError, ValueError):
        return False


def _extract_overview_clip(
    video_path: str,
    start_seconds: int,
    clip_length: int,
    codec_options: list[str],
    output_path: Path,
) -> None:
    """Extract one lossless overview clip without interleaving console progress output."""
    result = subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-nostats",
            "-y",
            "-ss",
            str(start_seconds),
            "-i",
            video_path,
            "-map",
            "0:V:0",
            "-t",
            str(clip_length),
            *codec_options,
            str(output_path),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or "FFmpeg failed while creating an overview clip."
        raise RuntimeError(detail)


def create_overview_video(
    video_path: str,
    output_folder: Path,
    interval: int,
    clip_length: int,
    skip_existing: bool = False,
    info: dict | None = None,
) -> Path:
    """Create a lossless overview video.

    This is done by taking a clip_length seconds long clip every interval seconds
    and concatenating the clips.
    """
    # The clips are UtVideo or FFV1, which most containers (e.g. MP4/WebM) do not support, so use MKV.
    overview_video = output_folder / "Overview_Video.mkv"
    settings_path = output_folder / "overview_settings.json"
    expected_settings = {"interval": interval, "clip_length": clip_length}

    if skip_existing and _overview_matches(
        overview_video, settings_path, video_path, expected_settings
    ):
        log.info(f"{overview_video} exists with matching settings. Skipping overview creation.")
        return overview_video

    video_info = info if info is not None else probe(video_path)
    duration = get_duration(video_info)
    if interval > duration:
        exit_program(f"The interval ({interval}s) may not be longer than the video ({duration}s).")
    if clip_length > duration:
        exit_program(
            f"The clip length ({clip_length}s) may not be longer than the video ({duration}s)."
        )

    # Clips start at 0s, interval s, 2 * interval s, etc., as long as the whole clip fits.
    clip_count = int((duration - clip_length) // interval) + 1
    overview_seconds = clip_count * clip_length
    try:
        free_disk_bytes: int | None = shutil.disk_usage(output_folder).free
    except OSError:
        free_disk_bytes = None

    codec_options = overview_codec_options(
        video_info,
        overview_seconds=overview_seconds,
        free_disk_bytes=free_disk_bytes,
    )
    if codec_options == FFV1_CODEC_OPTIONS and free_disk_bytes is not None:
        estimated_ffv1 = estimate_overview_size_bytes(video_info, overview_seconds, "ffv1")
        if estimated_ffv1 is not None:
            peak_ffv1 = estimated_ffv1 * OVERVIEW_PEAK_SPACE_MULTIPLIER
            if peak_ffv1 > free_disk_bytes:
                log.warning(
                    f"Estimated FFV1 overview disk usage (~{format_si(estimated_ffv1, 'B', 1)}, "
                    f"~{format_si(peak_ffv1, 'B', 1)} peak) may exceed available disk space "
                    f"({format_si(free_disk_bytes, 'B', 1)}). Consider using a larger --interval "
                    "or a smaller --clip-length."
                )

    clips_folder = output_folder / "clips"
    clips_folder.mkdir(exist_ok=True)
    tmp_path = overview_video.with_name(f"{overview_video.stem}.tmp{overview_video.suffix}")
    clip_names = []

    log.info(f"Creating a {clip_length} second clip every {interval} seconds from {video_path}...")
    line()

    try:
        clip_jobs = [
            (clip_number, (clip_number - 1) * interval, f"clip{clip_number}.mkv")
            for clip_number in range(1, clip_count + 1)
        ]
        clip_names = [clip_name for _, _, clip_name in clip_jobs]

        # Extract multiple clips concurrently (capped at 4 workers to avoid disk seek thrashing).
        max_workers = min(clip_count, os.cpu_count() or 1, 4)
        if max_workers <= 1:
            for clip_number, start_seconds, clip_name in clip_jobs:
                log.info(f"Creating clip {clip_number} of {clip_count}...")
                try:
                    _extract_overview_clip(
                        video_path,
                        start_seconds,
                        clip_length,
                        codec_options,
                        clips_folder / clip_name,
                    )
                except RuntimeError as error:
                    exit_program(str(error))
        else:
            log.info(f"Extracting {clip_count} clips using {max_workers} parallel workers...")
            completed = 0
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = [
                    executor.submit(
                        _extract_overview_clip,
                        video_path,
                        start_seconds,
                        clip_length,
                        codec_options,
                        clips_folder / clip_name,
                    )
                    for _, start_seconds, clip_name in clip_jobs
                ]
                try:
                    for future in as_completed(futures):
                        future.result()
                        completed += 1
                        log.info(f"Created clip {completed} of {clip_count}...")
                except RuntimeError as error:
                    for pending in futures:
                        pending.cancel()
                    exit_program(str(error))

        # FFmpeg's concat demuxer reads the list of clips from a text file.
        clips_list = clips_folder / "clips.txt"
        clips_list.write_text("".join(f"file '{name}'\n" for name in clip_names), encoding="utf-8")

        line()
        log.info("Concatenating the clips to create the overview video...")
        run_ffmpeg_quietly(
            [
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(clips_list),
                "-c",
                "copy",
                str(tmp_path),
            ]
        )
        tmp_path.replace(overview_video)
        settings_path.write_text(json.dumps(expected_settings, indent=2), encoding="utf-8")
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    finally:
        shutil.rmtree(clips_folder, ignore_errors=True)

    log.info("Done! The clips have been deleted as they are no longer needed.")
    log.info(f"Overview Video: {overview_video}")
    line()

    return overview_video
