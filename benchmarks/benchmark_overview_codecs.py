"""Benchmark lossless codecs for Overview Mode (encode speed, decode speed, size, bit-exactness)."""

import argparse
import subprocess
import tempfile
import time
from pathlib import Path

DEFAULT_VIDEO = Path(__file__).resolve().parent.parent / "ForBiggerFun.mp4"

CODEC_CASES = [
    ("ffv1 -level 3 (original)", ["-c:V", "ffv1", "-level", "3"]),
    (
        "ffv1 -level 3 -coder 0 -slices 16",
        ["-c:V", "ffv1", "-level", "3", "-coder", "0", "-slices", "16"],
    ),
    (
        "ffv1 -level 3 -coder 1 -slices 16",
        ["-c:V", "ffv1", "-level", "3", "-coder", "1", "-slices", "16"],
    ),
    ("utvideo", ["-c:V", "utvideo"]),
    ("ffvhuff", ["-c:V", "ffvhuff"]),
]


def frame_md5s(input_args: list[str]) -> list[str]:
    """Return per-frame MD5 hashes for the decoded video stream."""
    result = subprocess.run(
        ["ffmpeg", "-loglevel", "error", *input_args, "-f", "framemd5", "-"],
        capture_output=True,
        text=True,
        check=True,
    )
    return [
        line.split(",")[-1].strip()
        for line in result.stdout.splitlines()
        if line and not line.startswith("#")
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "-i", "--input", type=Path, default=DEFAULT_VIDEO, help="Input video path."
    )
    parser.add_argument(
        "-t",
        "--seconds",
        type=float,
        default=None,
        help="Optional clip length in seconds (default: full video).",
    )
    args = parser.parse_args()

    duration_args = ["-t", str(args.seconds)] if args.seconds is not None else []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        reference_hashes = frame_md5s(["-i", str(args.input), *duration_args, "-map", "0:V:0"])

        if args.seconds is None:
            input_size_bytes = args.input.stat().st_size
            duration_label = "full video"
        else:
            ref_clip = tmp_dir / "reference_clip.mkv"
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    str(args.input),
                    *duration_args,
                    "-c",
                    "copy",
                    str(ref_clip),
                ],
                check=True,
            )
            input_size_bytes = ref_clip.stat().st_size
            duration_label = f"{args.seconds:g}s"

        input_size_mb = input_size_bytes / 1_000_000
        print(
            f"Input: {args.input} ({duration_label}, {len(reference_hashes)} frames, "
            f"{input_size_mb:.2f} MB)\n"
        )
        print(
            f"{'Codec':38s} | {'Encode':>8s} | {'Decode':>8s} | {'Size':>9s} | "
            f"{'Size Increase':>13s} | Exact"
        )
        print("-" * 96)

        for index, (label, codec_opts) in enumerate(CODEC_CASES):
            output = tmp_dir / f"clip_{index}.mkv"
            start = time.perf_counter()
            result = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    str(args.input),
                    *duration_args,
                    "-map",
                    "0:V:0",
                    *codec_opts,
                    str(output),
                ],
                capture_output=True,
                text=True,
            )
            encode_time = time.perf_counter() - start
            if result.returncode != 0:
                print(f"{label:38s} | FAILED: {result.stderr.strip()}")
                continue

            decode_start = time.perf_counter()
            subprocess.run(
                ["ffmpeg", "-loglevel", "error", "-i", str(output), "-f", "null", "-"],
                check=True,
            )
            decode_time = time.perf_counter() - decode_start

            hashes = frame_md5s(["-i", str(output)])
            exact = hashes == reference_hashes
            output_size_bytes = output.stat().st_size
            size_mb = output_size_bytes / 1_000_000
            size_increase_pct = ((output_size_bytes - input_size_bytes) / input_size_bytes) * 100
            print(
                f"{label:38s} | {encode_time:7.3f}s | {decode_time:7.3f}s | "
                f"{size_mb:6.2f} MB | {size_increase_pct:+12.1f}% | {exact}"
            )


if __name__ == "__main__":
    main()
