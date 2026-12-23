"""Plots the graphs as PNG data URIs, so that they can be embedded in the HTML report."""

from base64 import b64encode
from io import BytesIO

import matplotlib

# The graphs are only saved, never shown in a window, so no GUI backend is needed.
matplotlib.use("Agg")
# Chunk long line paths so Agg stays fast and avoids overflow on videos with 100k+ frames.
matplotlib.rcParams["agg.path.chunksize"] = 10000

import matplotlib.pyplot as plt  # noqa: E402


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


def to_data_uri() -> str:
    """Return the current figure as a PNG data URI, and close it."""
    buffer = BytesIO()
    plt.tight_layout()
    plt.savefig(buffer, format="png", bbox_inches="tight")
    plt.close()
    return "data:image/png;base64," + b64encode(buffer.getvalue()).decode("ascii")
