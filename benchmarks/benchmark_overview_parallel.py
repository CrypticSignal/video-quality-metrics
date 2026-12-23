"""Benchmark sequential vs parallel clip extraction for Overview Mode."""

import argparse
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DEFAULT_VIDEO = Path(__file__).resolve().parent.parent / "ForBiggerFun.mp4"


def extract_clip(
    video_path: Path,
    clip_number: int,
    interval: int,
    clip_length: int,
    codec_options: list[str],
    output_dir: Path,
) -> None:
    output = output_dir / f"clip{clip_number}.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-nostats",
            "-ss",
            str((clip_number - 1) * interval),
            "-i",
            str(video_path),
            "-map",
            "0:V:0",
            "-t",
            str(clip_length),
            *codec_options,
            str(output),
        ],
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "-i", "--input", type=Path, default=DEFAULT_VIDEO, help="Input video path."
    )
    parser.add_argument("--interval", type=int, default=5, help="Interval between clips (s).")
    parser.add_argument(
        "-cl", "--clip-length", type=int, default=1, help="Length of each clip (s)."
    )
    parser.add_argument("--clips", type=int, default=12, help="Number of clips to extract.")
    parser.add_argument("--workers", type=int, default=4, help="Parallel worker count.")
    args = parser.parse_args()

    cases = [
        ("Sequential ffv1 -level 3", ["-c:V", "ffv1", "-level", "3"], 1),
        (
            f"Parallel ({args.workers}) ffv1 -level 3 -slices 16",
            ["-c:V", "ffv1", "-level", "3", "-slices", "16"],
            args.workers,
        ),
        (
            f"Parallel ({args.workers}) ffv1 -level 3 -coder 0 -slices 16",
            ["-c:V", "ffv1", "-level", "3", "-coder", "0", "-slices", "16"],
            args.workers,
        ),
        (f"Parallel ({args.workers}) utvideo", ["-c:V", "utvideo"], args.workers),
    ]

    print(
        f"Input: {args.input} | {args.clips} clips ({args.clip_length}s every {args.interval}s)\n"
    )
    print(f"{'Configuration':48s} | {'Time':>8s}")
    print("-" * 60)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        for index, (label, codec_opts, workers) in enumerate(cases):
            sub_dir = tmp_dir / f"run_{index}"
            sub_dir.mkdir()
            start = time.perf_counter()
            if workers <= 1:
                for clip_number in range(1, args.clips + 1):
                    extract_clip(
                        args.input,
                        clip_number,
                        args.interval,
                        args.clip_length,
                        codec_opts,
                        sub_dir,
                    )
            else:
                with ThreadPoolExecutor(max_workers=workers) as executor:
                    futures = [
                        executor.submit(
                            extract_clip,
                            args.input,
                            clip_number,
                            args.interval,
                            args.clip_length,
                            codec_opts,
                            sub_dir,
                        )
                        for clip_number in range(1, args.clips + 1)
                    ]
                    for future in futures:
                        future.result()
            elapsed = time.perf_counter() - start
            print(f"{label:48s} | {elapsed:7.3f}s")


if __name__ == "__main__":
    main()
