import json
import math
from argparse import Namespace
from pathlib import Path
from statistics import harmonic_mean

from utils import exit_program

# The name that libvmaf uses for each metric in its JSON log. PSNR and SSIM are only calculated
# from the luma (Y) channel, which the "(Y)" in their names says.
LIBVMAF_NAMES = {"VMAF": "vmaf", "PSNR (Y)": "psnr_y", "SSIM (Y)": "float_ssim"}


def enabled_metrics(args: Namespace) -> list[str]:
    metrics = ["VMAF"]
    if not args.disable_psnr:
        metrics.append("PSNR (Y)")
    if not args.disable_ssim:
        metrics.append("SSIM (Y)")
    return metrics


def percentile(values: list[float], p: float) -> float:
    """Return the p-th percentile (0 <= p <= 100) using linear interpolation."""
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (p / 100) * (len(ordered) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return ordered[low]
    fraction = rank - low
    return ordered[low] + fraction * (ordered[high] - ordered[low])


def harmonic_mean_score(values: list[float]) -> float:
    """Return the harmonic mean of non-negative scores (0.0 if any score is <= 0)."""
    if any(value <= 0 for value in values):
        return 0.0
    return harmonic_mean(values)


def read_per_frame_scores(
    json_path: Path, metrics: list[str], data: dict | None = None
) -> tuple[list[int], dict[str, list[float]]]:
    """Read libvmaf's JSON log (or an already-parsed dict).

    Returns the frame numbers and the per-frame scores of each metric, e.g.
    ([0, 1, ...], {"VMAF": [95.1, 94.8, ...], "PSNR (Y)": [...]})
    """
    if data is None:
        with open(json_path, encoding="utf-8") as f:
            data = json.load(f)

    frames = data.get("frames", [])
    if not frames:
        exit_program(f"No per-frame scores were found in {json_path}.")

    frame_numbers = [frame["frameNum"] for frame in frames]
    scores = {
        metric: [frame["metrics"][LIBVMAF_NAMES[metric]] for frame in frames] for metric in metrics
    }
    return frame_numbers, scores
