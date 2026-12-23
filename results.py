"""The rows of the results table, and how each column is shown."""

import csv
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from rich.console import Console
from rich.table import Table
from rich.text import Text

from utils import format_si


@dataclass
class ResultRow:
    """One row of the table: the original video, the reference video or a transcode."""

    label: str
    codec: str  # The video codec, which is listed under the table for the original and reference.
    size: int  # In bytes.
    bitrate: float | None  # The video bitrate in bits per second, if it could be found.
    bitrate_source: str | None  # The bitrate's confidence and method.
    transcode_time: float | None = None  # None if the video wasn't transcoded this time.
    mean_scores: dict[str, float] = field(default_factory=dict)  # Only set for transcodes.
    per_frame_graphs: dict[str, str] = field(default_factory=dict)  # Metric -> PNG data URI.
    encoder: str | None = None  # The encoder used to create this transcode.
    vmaf_low: float | None = None  # 1st percentile VMAF score.
    vmaf_min: float | None = None  # Minimum per-frame VMAF score.
    vmaf_harmonic: float | None = None  # Harmonic mean VMAF score.
    reference_size: int | None = None  # Size of the reference video in bytes, for % display.

    @property
    def is_transcode(self) -> bool:
        return bool(self.mean_scores)


@dataclass
class Column:
    name: str
    # The raw value is used to sort the rows and to find the highest value. None means "no value".
    value: Callable[[ResultRow], float | str | None]
    text: Callable[[ResultRow], str]
    # Whether the highest value is highlighted, as the best one. Only the quality metrics are,
    # because e.g. the smallest size or the lowest bitrate usually just means lower quality.
    highlight_highest: bool = False


def get_columns(first_column: str, metrics: list[str], decimal_places: int) -> list[Column]:
    def number(value: float | None) -> str:
        return "-" if value is None else f"{value:.{decimal_places}f}"

    def size_text(row: ResultRow) -> str:
        formatted = format_si(row.size, "B", decimal_places)
        if row.is_transcode and row.reference_size:
            return f"{formatted} ({row.size / row.reference_size:.1%})"
        return formatted

    def metric_column(metric: str) -> Column:
        return Column(
            metric,
            lambda row: row.mean_scores.get(metric),
            lambda row: number(row.mean_scores.get(metric)),
            highlight_highest=True,
        )

    metric_columns: list[Column] = []
    for metric in metrics:
        metric_columns.append(metric_column(metric))
        if metric == "VMAF":
            metric_columns.append(
                Column(
                    "VMAF (1st Percentile)",
                    lambda row: row.vmaf_low,
                    lambda row: number(row.vmaf_low),
                    highlight_highest=True,
                )
            )

    return [
        Column(first_column, lambda row: row.label, lambda row: row.label),
        Column(
            "Time Taken (s)",
            lambda row: row.transcode_time,
            lambda row: number(row.transcode_time),
        ),
        Column(
            "Size",
            lambda row: row.size,
            size_text,
        ),
        Column(
            "Video Bitrate",
            lambda row: row.bitrate,
            lambda row: (
                "N/A" if row.bitrate is None else format_si(row.bitrate, "bps", decimal_places)
            ),
        ),
    ] + metric_columns


def is_best(
    column: Column,
    row: ResultRow,
    rows: list[ResultRow],
    decimal_places: int | None = None,
) -> bool:
    """Return whether the row has the highest value in a highlighted column, out of the
    transcodes.

    When decimal_places is given, comparisons use rounded display precision so ties that look
    identical in the table are all highlighted. Nothing is best if fewer than two transcodes have
    a value.
    """
    values = [column.value(r) for r in rows if r.is_transcode and column.value(r) is not None]
    if not column.highlight_highest or not row.is_transcode or len(values) < 2:
        return False
    row_value = column.value(row)
    if row_value is None:
        return False
    if decimal_places is not None and isinstance(row_value, (int, float)):
        rounded = [round(v, decimal_places) for v in values if isinstance(v, (int, float))]
        return round(row_value, decimal_places) == max(rounded)
    return row_value == max(values)


def describe_bitrate_sources(rows: list[ResultRow]) -> list[str]:
    """Describe how each row's video bitrate was found, e.g.
    ["Video bitrate confidence = high, method = video packet sizes"].

    If the rows differ, each row is listed so that a less reliable bitrate stands out.
    """
    known_sources = {row.label: row.bitrate_source for row in rows if row.bitrate_source}
    if not known_sources:
        return []
    if len(set(known_sources.values())) == 1:
        return [f"Video bitrate {next(iter(known_sources.values()))}"]
    return ["Video bitrate:"] + [f"  {label}: {source}" for label, source in known_sources.items()]


def export_csv(
    csv_path: Path,
    first_column: str,
    metrics: list[str],
    rows: list[ResultRow],
    decimal_places: int,
) -> None:
    """Write the results table to a CSV file."""
    columns = get_columns(first_column, metrics, decimal_places)
    headers = [column.name for column in columns] + [
        "Size (Bytes)",
        "Video Bitrate (bps)",
        "VMAF Min",
        "VMAF Harmonic Mean",
    ]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        for row in rows:
            values = [column.text(row) for column in columns]
            values += [
                str(row.size),
                "" if row.bitrate is None else f"{row.bitrate:.{decimal_places}f}",
                "" if row.vmaf_min is None else f"{row.vmaf_min:.{decimal_places}f}",
                "" if row.vmaf_harmonic is None else f"{row.vmaf_harmonic:.{decimal_places}f}",
            ]
            writer.writerow(values)


def export_json(
    json_path: Path,
    first_column: str,
    metrics: list[str],
    rows: list[ResultRow],
    notes: list[str],
) -> None:
    """Write the structured results and notes to a JSON file."""
    payload = {
        "parameter": first_column,
        "metrics": metrics,
        "notes": notes,
        "rows": [
            {
                "label": row.label,
                "is_transcode": row.is_transcode,
                "encoder": row.encoder,
                "codec": row.codec,
                "size_bytes": row.size,
                "size_ratio": (
                    row.size / row.reference_size
                    if row.is_transcode and row.reference_size
                    else None
                ),
                "video_bitrate_bps": row.bitrate,
                "bitrate_source": row.bitrate_source,
                "transcode_time_s": row.transcode_time,
                "mean_scores": row.mean_scores,
                "vmaf_1pct_low": row.vmaf_low,
                "vmaf_min": row.vmaf_min,
                "vmaf_harmonic_mean": row.vmaf_harmonic,
            }
            for row in rows
        ],
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def print_results(
    first_column: str,
    metrics: list[str],
    rows: list[ResultRow],
    notes: list[str],
    decimal_places: int,
) -> None:
    """Print the results and the notes underneath them in the terminal."""
    columns = get_columns(first_column, metrics, decimal_places)
    table = Table(
        caption=f"{'/'.join(metrics)} values are the mean of the per-frame scores. "
        "VMAF (1st Percentile) is the score at or below which the worst 1% of frames fall "
        "(99% of frames scored at or above it). The best values are in green.",
        caption_justify="left",
    )
    for index, column in enumerate(columns):
        # The first column is the labels, and the rest are numbers. If the terminal is too
        # narrow, "fold" wraps the values onto more lines rather than cutting them off.
        justify = "left" if index == 0 else "right"
        table.add_column(column.name, justify=justify, overflow="fold")

    fixed_rows = [row for row in rows if not row.is_transcode]
    for row in rows:
        # Text objects are used so that e.g. "[" in a label isn't read as Rich's markup.
        cells = [
            Text(
                column.text(row),
                style="bold green" if is_best(column, row, rows, decimal_places) else "",
            )
            for column in columns
        ]
        # The original and reference videos are dimmed, and a line separates them from the
        # transcodes.
        table.add_row(
            *cells,
            style=None if row.is_transcode else "dim",
            end_section=bool(fixed_rows) and row is fixed_rows[-1],
        )

    console = Console()
    if not console.is_terminal:
        # Rich assumes a width of 80 characters if the output isn't a terminal (e.g. it is
        # redirected to a file), so don't limit the width.
        console.width = 1000
    console.print(table)
    console.print("\n".join(notes), markup=False, highlight=False)
