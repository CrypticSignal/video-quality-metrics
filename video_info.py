import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path
from time import perf_counter

from utils import exit_program, format_si, log


def probe(video_path: str | Path) -> dict:
    """Return FFprobe's information about the container ("format") and its "streams"."""
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_format",
                "-show_streams",
                "-of",
                "json",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as error:
        exit_program(f"FFprobe was unable to read {video_path}:\n{error.stderr.strip()}")
    return json.loads(result.stdout)


def get_duration(info: dict) -> float:
    return float(info["format"].get("duration", 0))


def get_video_stream(info: dict) -> dict | None:
    """Return the first real video stream (excluding attached pictures), or None if there isn't one."""
    return next(
        (
            stream
            for stream in info.get("streams", [])
            if stream.get("codec_type") == "video"
            and not stream.get("disposition", {}).get("attached_pic")
        ),
        None,
    )


# The transfer characteristics that HDR video uses, as FFprobe names them.
HDR_FORMATS = {"smpte2084": "PQ", "arib-std-b67": "HLG"}


def get_hdr_format(info: dict) -> str | None:
    """Return "PQ" or "HLG" if the first video stream is HDR, or None if it isn't."""
    video_stream = get_video_stream(info) or {}
    return HDR_FORMATS.get(video_stream.get("color_transfer"))


def _get_display_rotation(video_stream: dict) -> float:
    """Return the video stream's display rotation in degrees (0 if not rotated)."""
    for side_data in video_stream.get("side_data_list", []):
        rotation = side_data.get("rotation")
        if rotation is not None:
            try:
                return float(rotation)
            except (TypeError, ValueError):
                pass
    rotate_tag = video_stream.get("tags", {}).get("rotate")
    if rotate_tag is not None:
        try:
            return float(rotate_tag)
        except (TypeError, ValueError):
            pass
    return 0.0


def get_resolution_from_info(info: dict) -> tuple[int, int] | None:
    """Return the decoded (width, height) from FFprobe info, accounting for display rotation."""
    video_stream = get_video_stream(info)
    if not video_stream:
        return None
    width = video_stream.get("width")
    height = video_stream.get("height")
    if not (isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0):
        return None
    if abs(round(_get_display_rotation(video_stream))) % 180 == 90:
        return (height, width)
    return (width, height)


def get_resolution(
    video_path: str | Path, video_filters: str | None = None, info: dict | None = None
) -> tuple[int, int] | None:
    """Return the resolution of the video's frames as FFmpeg decodes them, after the filters
    (if any) are applied to them, e.g. a crop.

    This is the resolution that libvmaf sees. It can differ from the raw coded dimensions that
    FFprobe reports, e.g. FFmpeg rotates a phone video that is stored as 1920x1080 with a rotation
    of 90 degrees, so its frames are 1080x1920. When no video_filters are applied and FFprobe info
    is provided, the rotated dimensions are read directly from info without spawning FFmpeg.
    Returns None if it can't be found, e.g. because a filter is invalid.
    """
    if not video_filters and info is not None:
        resolution = get_resolution_from_info(info)
        if resolution is not None:
            return resolution

    # The showinfo filter logs each frame's size, e.g. " s:1920x800 ".
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-loglevel",
            "info",
            "-i",
            str(video_path),
            "-map",
            "0:V:0",
            "-frames:v",
            "1",
            "-vf",
            f"{video_filters},showinfo" if video_filters else "showinfo",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    match = re.search(r" s:(\d+)x(\d+) ", result.stderr)
    return (int(match[1]), int(match[2])) if match else None


def count_video_frames(video_path: str | Path) -> int | None:
    """Return the number of frames in the first video stream, or None if it can't be counted."""
    # Each packet of a video stream holds one frame. Counting them is much faster than decoding.
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "V:0",
            "-count_packets",
            "-show_entries",
            "stream=nb_read_packets",
            "-of",
            "csv=p=0",
            str(video_path),
        ],
        capture_output=True,
        text=True,
    )
    output = result.stdout.strip()
    return int(output) if output.isdigit() else None


def _get_frame_rate_fraction(info: dict) -> tuple[str, float] | None:
    """Return the first valid (fraction_str, fps) pair for the video stream, or None."""
    video_stream = get_video_stream(info)
    if video_stream is None:
        return None
    for key in ("r_frame_rate", "avg_frame_rate"):
        fraction = video_stream.get(key)
        if not fraction:
            continue
        try:
            fps = float(Fraction(fraction))
        except (ValueError, ZeroDivisionError):
            continue
        if fps > 0:
            return fraction, fps
    return None


def get_frame_rate_value(info: dict) -> float | None:
    """Return the numeric frame rate of the first video stream, or None if unavailable."""
    result = _get_frame_rate_fraction(info)
    return result[1] if result is not None else None


def get_frame_rate(info: dict) -> str:
    """Return the frame rate of the first video stream, e.g. "24000/1001 (23.976)"."""
    result = _get_frame_rate_fraction(info)
    if result is None:
        return "N/A"
    fraction, fps = result
    return f"{fraction} ({fps:.3f})"


def get_video_bitrate_and_frames(
    video_path: str | Path,
    info: dict,
    decimal_places: int,
    scan_packets: bool = True,
) -> tuple[float | None, str | None, int | None]:
    """Return the video bitrate (bps), how it was found, and the video packet count.

    Scanning the packets once gives both the total packet size (for bitrate) and the frame count,
    avoiding a second full-file FFprobe pass. Set scan_packets=False to use container/stream
    metadata without reading the whole file (e.g. for the original video when -t or --interval
    will create a shorter reference video).
    """
    duration = get_duration(info)
    streams = info["streams"]
    frame_count: int | None = None

    def describe(bitrate: float, confidence: str, method: str) -> tuple[float, str, int | None]:
        formatted_bitrate = format_si(bitrate, "bps", decimal_places)
        log.info(
            f"Video Bitrate: {formatted_bitrate} | Confidence: {confidence} | Method: {method}"
        )
        return bitrate, f"confidence = {confidence}, method = {method}", frame_count

    # Method 1: Total size of the video packets divided by the duration.
    if scan_packets and duration > 0:
        log.info(f"Calculating the video bitrate of {video_path} from its packet sizes...")
        total_bytes, packet_count = scan_video_packets(video_path, duration)
        if packet_count > 0:
            frame_count = packet_count
        if total_bytes > 0:
            return describe(total_bytes * 8 / duration, "high", "video packet sizes")

    # Method 2: The bitrate reported in the first real video stream's metadata.
    video_stream = get_video_stream(info)
    if video_stream and video_stream.get("bit_rate"):
        return describe(int(video_stream["bit_rate"]), "medium", "video stream metadata")

    # Method 3: The container's overall bitrate minus the bitrate of any audio streams.
    container_bitrate = info["format"].get("bit_rate")
    if container_bitrate:
        audio_bitrate = sum(
            int(stream["bit_rate"])
            for stream in streams
            if stream.get("codec_type") == "audio" and stream.get("bit_rate")
        )
        video_bitrate = int(container_bitrate) - audio_bitrate
        if video_bitrate > 0:
            return describe(video_bitrate, "low", "container derived (minus audio)")

    log.info("Unable to determine the video bitrate.")
    return None, None, frame_count


def get_video_bitrate(
    video_path: str | Path, info: dict, decimal_places: int
) -> tuple[float | None, str | None]:
    """Return the video bitrate in bits per second and how it was found."""
    bitrate, source, _ = get_video_bitrate_and_frames(video_path, info, decimal_places)
    return bitrate, source


def scan_video_packets(video_path: str | Path, duration: float) -> tuple[int, int]:
    """Return (total_bytes, packet_count) for the first video stream in a single FFprobe pass."""
    command = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "V:0",
        "-show_entries",
        "packet=pts_time,size",
        "-of",
        "csv=p=0",
        str(video_path),
    ]

    total_bytes = 0
    packet_count = 0
    last_progress_update = perf_counter()

    # Each line of output starts with "<pts_time>,<size>" (some containers append extra side-data
    # fields or a trailing comma). This can take a while for long videos, so log progress every 1s.
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as process:
        assert process.stdout is not None
        for output_line in process.stdout:
            pts_time, sep, rest = output_line.partition(",")
            if not sep:
                continue
            size = rest.partition(",")[0].strip()
            if size.isdigit():
                total_bytes += int(size)
                packet_count += 1

                # Only poll the clock periodically so large videos don't do a syscall per frame.
                if packet_count & 1023 == 0:
                    now = perf_counter()
                    if now - last_progress_update >= 1:
                        try:
                            log.info(f"Progress: {min(float(pts_time) / duration, 1):.1%}")
                        except ValueError:
                            pass
                        last_progress_update = now

    return total_bytes, packet_count
