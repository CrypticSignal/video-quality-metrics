"""Plots the graphs as PNG data URIs, so that they can be embedded in the HTML report."""

from base64 import b64encode
from collections import defaultdict
from io import BytesIO

import matplotlib

# The graphs are only saved, never shown in a window, so no GUI backend is needed.
matplotlib.use("Agg")
# Chunk long line paths so Agg stays fast and avoids overflow on videos with 100k+ frames.
matplotlib.rcParams["agg.path.chunksize"] = 10000

import matplotlib.pyplot as plt  # noqa: E402

from results import ResultRow  # noqa: E402


def plot_per_frame_graph(
    metric: str,
    frame_numbers: list[int],
    scores: list[float],
    mean_score: str,
    n_subsample: int,
    y_limits: tuple[float, float] | None = None,
) -> str:
    plt.figure(figsize=(10, 6))
    plt.suptitle(f"{metric}\nlibvmaf n_subsample: {n_subsample}")
    plt.xlabel("Frame Number")
    plt.ylabel(metric)
    plt.plot(frame_numbers, scores, label=f"{metric} ({mean_score})", color="#2563eb")
    if y_limits is not None:
        plt.ylim(y_limits)
    plt.grid(True, alpha=0.3)
    plt.legend(loc="lower right")
    return to_data_uri()


def plot_mean_vmaf_graph(
    x_label: str, labels: list[str], mean_vmafs: list[float], decimal_places: int
) -> str:
    """Plot a bar graph of the mean VMAF achieved with each parameter value/combination."""
    plt.figure(figsize=(10, 6))
    plt.suptitle(f"{x_label} vs VMAF")
    plt.xlabel(x_label)
    plt.ylabel("VMAF")

    positions = range(len(labels))
    best_score = (
        max(round(v, decimal_places) for v in mean_vmafs) if len(mean_vmafs) >= 2 else None
    )
    colours = [
        "#16a34a"
        if best_score is not None and round(v, decimal_places) == best_score
        else "#3b82f6"
        for v in mean_vmafs
    ]
    plt.bar(positions, mean_vmafs, color=colours)
    plt.xticks(positions, labels, rotation=45, ha="right")

    # Zoom in on the scores so that small differences are visible, leaving headroom for labels.
    y_min = max(0, min(mean_vmafs) - 1)
    y_top = max(mean_vmafs)
    span = max(y_top - y_min, 1.0)
    y_max = min(100.5, y_top + span * 0.18)
    plt.ylim(y_min, y_max)
    plt.grid(axis="y", alpha=0.3)

    for position, vmaf in zip(positions, mean_vmafs):
        plt.annotate(
            f"{vmaf:.{decimal_places}f}",
            xy=(position, vmaf),
            xytext=(0, 4),
            textcoords="offset points",
            ha="center",
            va="bottom",
            fontsize=9,
        )

    return to_data_uri()


def plot_bitrate_vs_vmaf_graph(rows: list[ResultRow], decimal_places: int) -> str | None:
    """Plot a Bitrate vs. Mean VMAF (rate-distortion) graph for transcodes with known bitrates."""
    points = [
        row
        for row in rows
        if row.is_transcode and row.bitrate is not None and "VMAF" in row.mean_scores
    ]
    if len(points) < 2:
        return None

    max_bitrate = max(row.bitrate for row in points if row.bitrate is not None)
    if max_bitrate >= 1_000_000:
        scale, unit = 1_000_000, "Mbps"
    else:
        scale, unit = 1_000, "Kbps"

    plt.figure(figsize=(10, 6))
    plt.suptitle("Video Bitrate vs Mean VMAF")
    plt.xlabel(f"Video Bitrate ({unit})")
    plt.ylabel("Mean VMAF")

    by_encoder: dict[str, list[ResultRow]] = defaultdict(list)
    for row in points:
        by_encoder[row.encoder or "Transcode"].append(row)

    palette = ["#2563eb", "#16a34a", "#ea580c", "#9333ea", "#dc2626", "#0891b2"]
    multiple_encoders = len(by_encoder) > 1

    for idx, (encoder, group) in enumerate(by_encoder.items()):
        group_sorted = sorted(group, key=lambda r: r.bitrate or 0)
        xs = [(r.bitrate or 0) / scale for r in group_sorted]
        ys = [r.mean_scores["VMAF"] for r in group_sorted]
        colour = palette[idx % len(palette)]
        plt.plot(
            xs,
            ys,
            marker="o",
            linewidth=1.8,
            markersize=7,
            color=colour,
            label=encoder if multiple_encoders else None,
        )
        for row, x, y in zip(group_sorted, xs, ys):
            short_label = (
                row.label.removeprefix(f"{encoder}: ") if multiple_encoders else row.label
            )
            plt.annotate(
                f"{short_label} ({y:.{decimal_places}f})",
                xy=(x, y),
                xytext=(5, 5),
                textcoords="offset points",
                fontsize=8,
            )

    if multiple_encoders:
        plt.legend(loc="lower right")
    plt.grid(True, alpha=0.3)
    return to_data_uri()


def to_data_uri() -> str:
    """Return the current figure as a PNG data URI, and close it."""
    buffer = BytesIO()
    plt.tight_layout()
    plt.savefig(buffer, format="png", bbox_inches="tight")
    plt.close()
    return "data:image/png;base64," + b64encode(buffer.getvalue()).decode("ascii")
