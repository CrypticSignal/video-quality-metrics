"""Optional ways of creating a shorter reference video, so that the program runs faster."""

import json
import shutil
import subprocess
from pathlib import Path

from utils import exit_program, line, log
from video_info import get_duration, probe


def run_ffmpeg_quietly(options: list[str]) -> None:
    """Run FFmpeg with the options, showing only its progress and errors. Exit if it fails."""
    try:
        subprocess.run(["ffmpeg", "-loglevel", "error", "-stats", "-y", *options], check=True)
    except subprocess.CalledProcessError:
        exit_program("FFmpeg failed. Its error message is above.")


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


def create_overview_video(
    video_path: str,
    output_folder: Path,
    interval: int,
    clip_length: int,
    skip_existing: bool = False,
) -> Path:
    """Create a lossless overview video.

    This is done by taking a clip_length seconds long clip every interval seconds
    and concatenating the clips.
    """
    # The clips are FFV1, which most containers (e.g. MP4 and WebM) do not support, so use MKV.
    overview_video = output_folder / "Overview_Video.mkv"
    settings_path = output_folder / "overview_settings.json"
    expected_settings = {"interval": interval, "clip_length": clip_length}

    if skip_existing and _overview_matches(
        overview_video, settings_path, video_path, expected_settings
    ):
        log.info(f"{overview_video} exists with matching settings. Skipping overview creation.")
        return overview_video

    duration = get_duration(probe(video_path))
    if interval > duration:
        exit_program(f"The interval ({interval}s) may not be longer than the video ({duration}s).")
    if clip_length > duration:
        exit_program(
            f"The clip length ({clip_length}s) may not be longer than the video ({duration}s)."
        )

    clips_folder = output_folder / "clips"
    clips_folder.mkdir(exist_ok=True)
    tmp_path = overview_video.with_name(f"{overview_video.stem}.tmp{overview_video.suffix}")
    clip_names = []

    log.info(f"Creating a {clip_length} second clip every {interval} seconds from {video_path}...")
    line()

    try:
        # Clips start at 0s, interval s, 2 * interval s, etc., as long as the whole clip fits.
        clip_count = int((duration - clip_length) // interval) + 1
        for clip_number in range(1, clip_count + 1):
            clip_name = f"clip{clip_number}.mkv"
            clip_names.append(clip_name)
            log.info(f"Creating clip {clip_number} of {clip_count}...")
            run_ffmpeg_quietly(
                [
                    "-ss",
                    str((clip_number - 1) * interval),
                    "-i",
                    video_path,
                    "-map",
                    "0:V:0",
                    "-t",
                    str(clip_length),
                    # FFV1 is lossless for far more pixel formats than x264's -crf 0 (e.g. RGB and
                    # 12-bit video), and is much faster to encode. Every frame is a keyframe, so the
                    # clips can be concatenated without re-encoding. Level 3 allows multithreading.
                    "-c:V",
                    "ffv1",
                    "-level",
                    "3",
                    str(clips_folder / clip_name),
                ]
            )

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
