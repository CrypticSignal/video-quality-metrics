"""Benchmark Matplotlib per-frame graph rendering (single-pass vs double-pass and layout modes)."""

import argparse
import sys
import time
from io import BytesIO
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from graphs import plot_per_frame_graph  # noqa: E402


def benchmark_layout_modes(frame_count: int, iterations: int) -> None:
    xs = list(range(frame_count))
    ys = [95.0 + (i % 100) * 0.03 for i in xs]

    print(f"\nLayout modes ({frame_count} frames x {iterations} plots):")
    for mode in ("tight+bbox", "constrained", "tight_rect"):
        start = time.perf_counter()
        for _ in range(iterations):
            fig = plt.figure(
                figsize=(10, 6), layout="constrained" if mode == "constrained" else None
            )
            fig.suptitle("VMAF\nlibvmaf n_subsample: 1")
            ax = fig.add_subplot()
            ax.set_xlabel("Frame Number")
            ax.set_ylabel("VMAF")
            ax.plot(xs, ys, label="VMAF (96.500)", color="#2563eb")
            ax.grid(True, alpha=0.3)
            ax.legend(loc="lower right")
            buffer = BytesIO()
            if mode == "tight+bbox":
                fig.tight_layout()
                fig.savefig(buffer, format="png", bbox_inches="tight")
            elif mode == "constrained":
                fig.savefig(buffer, format="png")
            else:
                fig.tight_layout(rect=(0, 0, 1, 0.93))
                fig.savefig(buffer, format="png")
            plt.close(fig)
        print(f"  {mode:12s}: {time.perf_counter() - start:.3f}s")


def benchmark_single_vs_double_pass(frame_count: int, comparisons: int, metrics: int) -> None:
    xs = list(range(frame_count))
    ys = [95.0 + (i % 100) * 0.03 for i in xs]
    total_plots = comparisons * metrics

    print(
        f"Single-pass vs double-pass plotting "
        f"({comparisons} comparisons x {metrics} metrics = {total_plots} graphs, "
        f"{frame_count} frames):"
    )

    start_double = time.perf_counter()
    for _ in range(total_plots * 2):
        plot_per_frame_graph("VMAF", xs, ys, "96.500", 1, y_limits=(94.0, 99.0))
    double_time = time.perf_counter() - start_double

    start_single = time.perf_counter()
    for _ in range(total_plots):
        plot_per_frame_graph("VMAF", xs, ys, "96.500", 1, y_limits=(94.0, 99.0))
    single_time = time.perf_counter() - start_single

    print(f"  Double pass (plot + re-plot): {double_time:.3f}s")
    print(
        f"  Single pass (deferred):       {single_time:.3f}s ({double_time / single_time:.2f}x faster)"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=int, default=10000, help="Number of frames per plot.")
    parser.add_argument("--comparisons", type=int, default=5, help="Simulated comparisons count.")
    parser.add_argument("--metrics", type=int, default=3, help="Number of metrics per comparison.")
    parser.add_argument("--iterations", type=int, default=10, help="Plots per layout mode.")
    args = parser.parse_args()

    benchmark_single_vs_double_pass(args.frames, args.comparisons, args.metrics)
    benchmark_layout_modes(args.frames, args.iterations)


if __name__ == "__main__":
    main()
