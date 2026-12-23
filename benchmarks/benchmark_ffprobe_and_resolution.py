"""Benchmark metadata vs subprocess overhead (resolution, packet scan, and settings sidecar)."""

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from main import save_settings  # noqa: E402
from video_info import get_resolution, get_video_bitrate_and_frames, probe  # noqa: E402

DEFAULT_VIDEO = REPO_ROOT / "ForBiggerFun.mp4"


def benchmark_resolution(video_path: Path, iterations: int) -> None:
    info = probe(video_path)

    start_ffmpeg = time.perf_counter()
    for _ in range(iterations):
        get_resolution(video_path)
    ffmpeg_time = time.perf_counter() - start_ffmpeg

    start_info = time.perf_counter()
    for _ in range(iterations):
        get_resolution(video_path, info=info)
    info_time = time.perf_counter() - start_info

    print(f"Resolution lookup ({iterations} calls):")
    print(f"  Spawning ffmpeg showinfo: {ffmpeg_time * 1000:.2f} ms")
    print(f"  Reading probe() metadata: {info_time * 1000:.4f} ms")


def benchmark_bitrate_lookup(video_path: Path) -> None:
    info = probe(video_path)

    start_scan = time.perf_counter()
    get_video_bitrate_and_frames(video_path, info, decimal_places=3, scan_packets=True)
    scan_time = time.perf_counter() - start_scan

    start_meta = time.perf_counter()
    get_video_bitrate_and_frames(video_path, info, decimal_places=3, scan_packets=False)
    meta_time = time.perf_counter() - start_meta

    print("\nOriginal video bitrate lookup:")
    print(f"  Full packet scan (ffprobe): {scan_time * 1000:.2f} ms")
    print(f"  Metadata-only (-t/overview): {meta_time * 1000:.4f} ms")


def benchmark_settings_storage(frame_count: int) -> None:
    payload = {
        "version": "2.3.1",
        "frames": [
            {
                "frameNum": i,
                "metrics": {"vmaf": 95.123, "psnr_y": 45.678, "float_ssim": 0.995},
            }
            for i in range(frame_count)
        ],
    }
    settings = {"metrics": ["VMAF", "PSNR (Y)", "SSIM (Y)"], "n_subsample": 1}

    with tempfile.TemporaryDirectory() as tmp:
        json_path = Path(tmp) / "per_frame_metrics.json"
        json_path.write_text(json.dumps(payload), encoding="utf-8")
        size_mb = json_path.stat().st_size / 1_000_000

        start_rewrite = time.perf_counter()
        data = json.loads(json_path.read_text(encoding="utf-8"))
        data["vqm_settings"] = settings
        json_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        rewrite_time = time.perf_counter() - start_rewrite

        start_sidecar = time.perf_counter()
        save_settings(json_path, settings)
        sidecar_time = time.perf_counter() - start_sidecar

    print(f"\nSaving vqm_settings ({frame_count} frames, {size_mb:.1f} MB JSON):")
    print(f"  Rewriting per_frame_metrics.json (indent=2): {rewrite_time * 1000:.2f} ms")
    print(f"  Writing sidecar vqm_settings.json:           {sidecar_time * 1000:.4f} ms")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "-i", "--input", type=Path, default=DEFAULT_VIDEO, help="Input video path."
    )
    parser.add_argument("--iterations", type=int, default=5, help="Resolution lookup iterations.")
    parser.add_argument(
        "--frames", type=int, default=50000, help="Frame count for JSON settings benchmark."
    )
    args = parser.parse_args()

    benchmark_resolution(args.input, args.iterations)
    benchmark_bitrate_lookup(args.input)
    benchmark_settings_storage(args.frames)


if __name__ == "__main__":
    main()
