"""Benchmark the effect of --disable-psnr and --disable-ssim on libvmaf runtime."""

import argparse
import os
import statistics
import subprocess
import sys
import tempfile
import time
from argparse import Namespace
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from ffmpeg_tasks import build_quality_metrics_command, check_ffmpeg  # noqa: E402
from video_info import get_resolution, probe  # noqa: E402

DEFAULT_VIDEO = REPO_ROOT / "ForBiggerFun.mp4"

CASES = [
    ("VMAF + PSNR + SSIM (default)", False, False),
    ("VMAF + SSIM (--disable-psnr)", True, False),
    ("VMAF + PSNR (--disable-ssim)", False, True),
    ("VMAF only (--disable-psnr --disable-ssim)", True, True),
]


def prepare_videos(
    input_video: Path,
    distorted_video: Path | None,
    seconds: float | None,
    crf: int,
    preset: str,
    tmp_dir: Path,
) -> tuple[Path, Path]:
    """Return (reference_video, distorted_video), cutting/transcoding into tmp_dir if needed."""
    if distorted_video is not None:
        return input_video, distorted_video

    reference_video = input_video
    if seconds is not None:
        reference_video = tmp_dir / "reference.mkv"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(input_video),
                "-t",
                str(seconds),
                "-map",
                "0:V:0",
                "-c",
                "copy",
                str(reference_video),
            ],
            check=True,
        )

    transcoded = tmp_dir / "distorted.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(reference_video),
            "-map",
            "0:V:0",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            str(crf),
            str(transcoded),
        ],
        check=True,
    )
    return reference_video, transcoded


def time_libvmaf(command: list[str], runs: int) -> list[float]:
    """Run the libvmaf FFmpeg command `runs` times and return elapsed times in seconds."""
    timings: list[float] = []
    for _ in range(runs):
        start = time.perf_counter()
        result = subprocess.run(command, capture_output=True, text=True)
        elapsed = time.perf_counter() - start
        if result.returncode != 0:
            raise RuntimeError(
                f"FFmpeg libvmaf command failed (exit {result.returncode}):\n{result.stderr}"
            )
        timings.append(elapsed)
    return timings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "-i", "--input", type=Path, default=DEFAULT_VIDEO, help="Input reference video path."
    )
    parser.add_argument(
        "--distorted",
        type=Path,
        default=None,
        help="Optional pre-transcoded distorted video. If omitted, one is transcoded once with libx264.",
    )
    parser.add_argument(
        "-t",
        "--seconds",
        type=float,
        default=None,
        help="Optional clip length in seconds (default: full video). Ignored with --distorted.",
    )
    parser.add_argument(
        "--crf", type=int, default=23, help="CRF for auto-generated libx264 transcode."
    )
    parser.add_argument(
        "--preset",
        type=str,
        default="veryfast",
        help="libx264 preset for auto-generated transcode.",
    )
    parser.add_argument(
        "-n", "--n-subsample", type=int, default=1, help="libvmaf n_subsample value."
    )
    parser.add_argument(
        "--n-threads",
        type=int,
        default=os.cpu_count() or 1,
        help="libvmaf n_threads value.",
    )
    parser.add_argument("--phone-model", action="store_true", help="Enable VMAF phone model.")
    parser.add_argument(
        "--4k-model", dest="four_k_model", action="store_true", help="Use the VMAF 4K model."
    )
    parser.add_argument("--neg-model", action="store_true", help="Use the VMAF NEG model.")
    parser.add_argument(
        "--runs",
        type=int,
        default=1,
        help="Number of timed runs per configuration (reports median when > 1).",
    )
    args = parser.parse_args()

    if args.runs < 1:
        parser.error("--runs must be at least 1")
    if args.seconds is not None and args.seconds <= 0:
        parser.error("--seconds must be greater than 0")
    if args.four_k_model and (args.phone_model or args.neg_model):
        parser.error("--4k-model cannot be used with --phone-model or --neg-model")

    check_ffmpeg()

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        reference_video, distorted_video = prepare_videos(
            args.input, args.distorted, args.seconds, args.crf, args.preset, tmp_dir
        )

        reference_info = probe(reference_video)
        distorted_info = probe(distorted_video)
        reference_resolution = get_resolution(reference_video, info=reference_info)
        distorted_resolution = get_resolution(distorted_video, info=distorted_info)
        scale_distorted = (
            reference_resolution is not None
            and distorted_resolution is not None
            and distorted_resolution != reference_resolution
        )

        res_text = (
            f"{reference_resolution[0]}x{reference_resolution[1]}"
            if reference_resolution
            else "unknown resolution"
        )
        length_text = f", {args.seconds:g}s clip" if (args.seconds and not args.distorted) else ""
        print(
            f"Input: {args.input} ({res_text}{length_text}) | "
            f"n_subsample={args.n_subsample}, n_threads={args.n_threads}, runs={args.runs}\n"
        )

        time_col = "Median" if args.runs > 1 else "Time"
        print(f"{'Configuration':42s} | {time_col:>8s} | {'Speedup':>8s} | {'Saved':>7s}")
        print("-" * 74)

        baseline: float | None = None
        for index, (label, disable_psnr, disable_ssim) in enumerate(CASES):
            json_path = tmp_dir / f"metrics_{index}.json"
            vmaf_args = Namespace(
                disable_psnr=disable_psnr,
                disable_ssim=disable_ssim,
                n_subsample=args.n_subsample,
                n_threads=args.n_threads,
                phone_model=args.phone_model,
                four_k_model=args.four_k_model,
                neg_model=args.neg_model,
                video_filters=None,
            )
            command = build_quality_metrics_command(
                reference_video,
                distorted_video,
                json_path,
                reference_resolution,
                vmaf_args,
                scale_distorted=scale_distorted,
            )
            timings = time_libvmaf(command, args.runs)
            elapsed = statistics.median(timings)
            if baseline is None:
                baseline = elapsed

            speedup = baseline / elapsed if elapsed > 0 else float("inf")
            saved_pct = ((baseline - elapsed) / baseline * 100.0) if baseline > 0 else 0.0
            print(f"{label:42s} | {elapsed:7.3f}s | {speedup:7.2f}x | {saved_pct:6.1f}%")


if __name__ == "__main__":
    main()
