import glob
import json
import re
import shlex
import sys
from argparse import Namespace
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean

from args import parser
from ffmpeg_tasks import (
    build_quality_metrics_command,
    build_transcode_command,
    calculate_quality_metrics,
    check_ffmpeg,
    transcode,
    vmaf_model_path,
)
from graphs import plot_bitrate_vs_vmaf_graph, plot_mean_vmaf_graph, plot_per_frame_graph
from metrics import enabled_metrics, harmonic_mean_score, percentile, read_per_frame_scores
from reference_video import create_overview_video, cut_video
from report import write_report
from results import (
    ResultRow,
    describe_bitrate_sources,
    export_csv,
    export_json,
    print_results,
)
from utils import VERSION_DATE, exit_program, line, log, setup_logging
from video_info import (
    count_video_frames,
    get_frame_rate,
    get_hdr_format,
    get_resolution,
    get_video_bitrate_and_frames,
    get_video_stream,
    probe,
)


def sanitise(name: str) -> str:
    """Replace any character that may not be valid in a file or folder name."""
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name)


def get_encoders(args: Namespace) -> list[str]:
    """Return the selected video encoder(s) as a list."""
    return [args.encoder] if isinstance(args.encoder, str) else list(args.encoder)


@dataclass
class Comparison:
    """One set of encoder options to test, e.g. "-crf 23" or "-preset slow -crf 24"."""

    label: str  # Shown in the table and the bar graph.
    encoder: str  # FFmpeg video encoder, e.g. "libx264".
    encoder_options: list[str]
    name: str  # Used to name the output folder and the transcoded video.


def get_comparisons(args: Namespace) -> list[Comparison]:
    encoders = get_encoders(args)
    multiple_encoders = len(encoders) > 1
    comparisons: list[Comparison] = []

    if args.combinations:
        # e.g. "preset slow crf 24,preset medium crf 23"
        for raw_combination in args.combinations.split(","):
            try:
                words = shlex.split(raw_combination)
            except ValueError as error:
                raise ValueError(f"Invalid combination '{raw_combination}': {error}") from None
            if not words:
                raise ValueError(
                    "Empty combination in -c/--combinations. Check for extra or trailing commas."
                )
            if len(words) % 2 != 0:
                raise ValueError(
                    f"Combination '{raw_combination.strip()}' must contain parameter/value pairs."
                )

            options: list[str] = []
            name_parts: list[str] = []
            for i, word in enumerate(words):
                if i % 2 == 0:
                    option_name = word.lstrip("-")
                    if not option_name:
                        raise ValueError(
                            f"Empty parameter name in combination '{raw_combination}'."
                        )
                    options.append(f"-{option_name}")
                    name_parts.append(option_name)
                else:
                    options.append(word)
                    name_parts.append(word)

            base_label = " ".join(options)
            suffix = "_".join(name_parts)
            for encoder in encoders:
                label = f"{encoder}: {base_label}" if multiple_encoders else base_label
                comparisons.append(
                    Comparison(label, encoder, list(options), sanitise(f"{encoder}_{suffix}"))
                )
    else:
        parameter = args.parameter.lstrip("-")
        if not parameter:
            raise ValueError("Parameter (-p/--parameter) cannot be empty.")
        for encoder in encoders:
            for value in args.values:
                label = f"{encoder}: {value}" if multiple_encoders else value
                comparisons.append(
                    Comparison(
                        label,
                        encoder,
                        [f"-{parameter}", value],
                        sanitise(f"{encoder}_{parameter}_{value}"),
                    )
                )

    seen_names: dict[str, str] = {}
    for comparison in comparisons:
        if comparison.name in seen_names:
            raise ValueError(
                f"Duplicate or colliding comparison '{comparison.label}' and "
                f"'{seen_names[comparison.name]}' (both map to '{comparison.name}')."
            )
        seen_names[comparison.name] = comparison.label

    return comparisons


def get_folder_names(input_videos: list[str]) -> dict[str, str]:
    """Return the name to base each video's output folder on.

    This is the filename, unless another input video has the same filename (e.g. a/clip.mp4 and
    b/clip.mp4), in which case the whole path is used so that the results don't overwrite each
    other.
    """
    filenames = [Path(video).name for video in input_videos]
    return {
        video: filename if filenames.count(filename) == 1 else video
        for video, filename in zip(input_videos, filenames)
    }


def get_output_folder(
    filename: str, args: Namespace, multiple_inputs: bool, create: bool = True
) -> Path:
    if args.interval:
        name = f"{filename}_overview_mode"
    elif args.combinations:
        name = f"{filename}_combination_mode"
    else:
        name = filename

    # The user's own folder is used as given, so that it can be a path or contain spaces.
    # Only the names that this program generates are sanitised.
    if not args.output_folder:
        output_folder = Path(sanitise(name))
    elif multiple_inputs:
        # Give each video its own subfolder so that the results don't overwrite each other.
        output_folder = Path(args.output_folder) / sanitise(name)
    else:
        output_folder = Path(args.output_folder)

    if create:
        output_folder.mkdir(parents=True, exist_ok=True)
    return output_folder


def video_row(
    label: str,
    video_path: str | Path,
    info: dict,
    args: Namespace,
    reference_size: int | None = None,
    scan_packets: bool = True,
) -> tuple[ResultRow, int | None]:
    """Return the table row of a video (without quality metrics) and its video packet count."""
    bitrate, bitrate_source, frame_count = get_video_bitrate_and_frames(
        video_path, info, args.decimal_places, scan_packets=scan_packets
    )
    row = ResultRow(
        label,
        get_codec(info),
        int(info["format"]["size"]),
        bitrate,
        bitrate_source,
        reference_size=reference_size,
    )
    return row, frame_count


def get_codec(info: dict) -> str:
    video_stream = get_video_stream(info)
    return video_stream.get("codec_name", "N/A") if video_stream else "N/A"


def get_notes(
    filename: str, rows: list[ResultRow], hdr_format: str | None, args: Namespace
) -> list[str]:
    """Return the notes that go underneath the table."""
    notes = describe_bitrate_sources(rows) + [f"Original File: {filename}"]
    # e.g. "Original video codec: h264". The transcodes' codec is shown as the encoder below.
    notes += [
        f"{row.label.capitalize()} codec: {row.codec}" for row in rows if not row.is_transcode
    ]
    if args.transcode_length:
        notes.append(f"Only the first {args.transcode_length:g}s was used.")
    if args.interval:
        clip_length = 1 if getattr(args, "clip_length", None) is None else args.clip_length
        notes.append(f"Overview Mode: a {clip_length}s clip was taken every {args.interval}s.")
    encoders = ", ".join(get_encoders(args))
    notes.append(f"Transcoded with: {encoders}")
    notes.append(f"FFmpeg output options: {args.output_options}")
    if args.video_filters:
        notes.append(
            "Filter(s) applied to original video before quality metrics calculation: "
            f"{args.video_filters}"
        )
    model_name = vmaf_model_path(args).name
    if getattr(args, "phone_model", False):
        model_name += " (phone model)"
    notes.append(f"VMAF model: {model_name}")
    notes.append(f"libvmaf n_subsample: {args.n_subsample}")
    if hdr_format:
        notes.append(hdr_warning(filename, hdr_format))
    luma_metrics = [metric for metric in enabled_metrics(args) if metric != "VMAF"]
    if luma_metrics:
        # e.g. "PSNR (Y) and SSIM (Y) are calculated from the luma (brightness) channel only."
        verb = "is" if len(luma_metrics) == 1 else "are"
        notes.append(
            f"{' and '.join(luma_metrics)} {verb} calculated from the luma (brightness) "
            "channel only."
        )
    return notes


# The key that the settings used to calculate the quality metrics are saved under, in libvmaf's
# JSON log.
SETTINGS_KEY = "vqm_settings"


def quality_metrics_settings(args: Namespace) -> dict:
    """Return the settings that affect the quality metrics."""
    clip_length = 1 if args.clip_length is None else args.clip_length
    return {
        "metrics": enabled_metrics(args),
        "model": vmaf_model_path(args).name,
        "phone_model": args.phone_model,
        "n_subsample": args.n_subsample,
        "video_filters": args.video_filters,
        "transcode_length": args.transcode_length,
        "interval": args.interval,
        "clip_length": clip_length if args.interval else None,
    }


def settings_path_for(json_path: Path) -> Path:
    """Return the sidecar file path that stores the settings used for json_path."""
    return json_path.with_name("vqm_settings.json")


def save_settings(json_path: Path, settings: dict) -> None:
    """Save the quality metrics settings in a small sidecar file next to libvmaf's JSON log.

    Writing a tiny sidecar file avoids re-serializing and rewriting libvmaf's potentially
    multi-megabyte per-frame JSON log just to store metadata.
    """
    settings_path_for(json_path).write_text(json.dumps(settings, indent=2), encoding="utf-8")


def load_reusable_scores(
    json_path: Path,
    transcoded_video: Path,
    settings: dict,
    reference_video: str | Path | None = None,
) -> tuple[dict | None, str | None]:
    """Return (parsed_data, None) if saved scores can be reused, or (None, reason) otherwise."""
    if not json_path.exists():
        return None, "it does not exist"
    json_mtime = json_path.stat().st_mtime
    if json_mtime <= transcoded_video.stat().st_mtime:
        return None, "it is older than the transcoded video"
    if reference_video is not None and json_mtime <= Path(reference_video).stat().st_mtime:
        return None, "it is older than the reference video"

    # Check the small sidecar file first so mismatched settings are rejected without parsing
    # libvmaf's entire per-frame JSON log. Fall back to the embedded key for backwards compatibility.
    sidecar_path = settings_path_for(json_path)
    if sidecar_path.exists():
        try:
            saved_settings = json.loads(sidecar_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None, "it could not be read"
        if saved_settings != settings:
            return None, "it was calculated with different settings"
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None, "it could not be read"
        return data, None

    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "it could not be read"
    saved_settings = data.get(SETTINGS_KEY)
    if saved_settings is None:
        return None, "the settings used to calculate it are unknown"
    if saved_settings != settings:
        return None, "it was calculated with different settings"
    return data, None


def reason_to_recalculate(
    json_path: Path,
    transcoded_video: Path,
    settings: dict,
    reference_video: str | Path | None = None,
) -> str | None:
    """Return why the saved quality metrics can't be reused, or None if they can."""
    _, reason = load_reusable_scores(json_path, transcoded_video, settings, reference_video)
    return reason


def warn_if_mismatched(
    transcoded_video: Path,
    transcoded_frame_count: int | None,
    reference_frame_count: int | None,
    reference_resolution: tuple[int, int] | None,
    args: Namespace,
    transcoded_info: dict | None = None,
) -> tuple[int, int] | None:
    """Warn if the transcode's frame count or resolution differs from the reference video's.

    Returns the transcoded video's decoded (width, height), or None if it couldn't be determined.
    """
    # libvmaf compares the frames in order, so a frame that was dropped or duplicated when
    # transcoding means that every frame after it is compared against the wrong frame.
    frame_count = (
        transcoded_frame_count
        if transcoded_frame_count is not None
        else count_video_frames(transcoded_video)
    )
    if reference_frame_count and frame_count and frame_count != reference_frame_count:
        log.warning(
            f"Warning: {transcoded_video} has {frame_count} frames but the reference video has "
            f"{reference_frame_count}, so the quality metrics may be inaccurate."
        )

    # The transcode is scaled to the reference's resolution so that libvmaf can compare them.
    # This is expected if the transcode was scaled on purpose, but it also happens if e.g. the
    # reference was cropped with -vf and the transcode wasn't, which makes the scores meaningless.
    resolution = get_resolution(transcoded_video, info=transcoded_info)
    if reference_resolution and resolution and resolution != reference_resolution:
        log.warning(
            f"Warning: {transcoded_video} is {resolution[0]}x{resolution[1]} but the reference "
            f"video is {reference_resolution[0]}x{reference_resolution[1]}"
            + (" after the -vf filter(s)" if args.video_filters else "")
            + ", so the transcode will be scaled to that resolution before the quality metrics "
            "are calculated. If you didn't intend to change the resolution, check that the "
            "same filters were applied to the transcode (e.g. with --output-options)."
        )
    return resolution


def compute_shared_y_limits(metric: str, all_scores: list[float]) -> tuple[float, float]:
    """Return shared (y_min, y_max) limits so per-frame graphs are directly comparable."""
    low, high = min(all_scores), max(all_scores)
    min_pad = 0.002 if metric == "SSIM (Y)" else 0.5
    pad = max((high - low) * 0.05, min_pad)
    y_min = max(0.0, low - pad)
    y_max = high + pad
    if metric == "VMAF":
        y_max = min(100.0, y_max)
    elif metric == "SSIM (Y)":
        y_max = min(1.0, y_max)
    return y_min, y_max


def run_comparison(
    comparison: Comparison,
    reference_video: str | Path,
    reference_size: int,
    reference_frame_count: int | None,
    reference_resolution: tuple[int, int] | None,
    output_folder: Path,
    metrics: list[str],
    args: Namespace,
) -> tuple[ResultRow, list[int], dict[str, list[float]]]:
    """Transcode the reference video, calculate the quality metrics and return the table row."""
    folder = output_folder / comparison.name
    folder.mkdir(exist_ok=True)
    transcoded_video = folder / f"{comparison.name}.mkv"
    json_path = folder / "per_frame_metrics.json"

    if args.skip_transcoding and transcoded_video.exists():
        log.info(f"{transcoded_video} exists. Skipping transcoding.")
        transcode_time = None
    else:
        transcode_time = transcode(
            reference_video, comparison.encoder, comparison.encoder_options, transcoded_video, args
        )

    transcoded_info = probe(transcoded_video)
    row, transcoded_frame_count = video_row(
        comparison.label, transcoded_video, transcoded_info, args, reference_size=reference_size
    )
    row.encoder = comparison.encoder
    row.transcode_time = transcode_time
    transcoded_resolution = warn_if_mismatched(
        transcoded_video,
        transcoded_frame_count,
        reference_frame_count,
        reference_resolution,
        args,
        transcoded_info=transcoded_info,
    )

    # The scores are only reused if they were calculated after the video and reference were last
    # updated, and with the same settings.
    settings = quality_metrics_settings(args)
    metrics_data: dict | None = None
    if args.skip_libvmaf:
        metrics_data, reason = load_reusable_scores(
            json_path, transcoded_video, settings, reference_video
        )
        if metrics_data is not None:
            log.info(f"{json_path} exists. Skipping quality metrics calculation.")
        else:
            log.info(f"Not reusing {json_path} because {reason}.")
    if metrics_data is None:
        scale_distorted = (
            transcoded_resolution is None or transcoded_resolution != reference_resolution
        )
        calculate_quality_metrics(
            reference_video,
            transcoded_video,
            json_path,
            reference_resolution,
            args,
            scale_distorted=scale_distorted,
        )
        save_settings(json_path, settings)

    frame_numbers, scores = read_per_frame_scores(json_path, metrics, data=metrics_data)
    for metric in metrics:
        row.mean_scores[metric] = fmean(scores[metric])

    vmaf_scores = scores["VMAF"]
    row.vmaf_low = percentile(vmaf_scores, 1)
    row.vmaf_min = min(vmaf_scores)
    row.vmaf_harmonic = harmonic_mean_score(vmaf_scores)

    if args.delete_transcodes:
        transcoded_video.unlink(missing_ok=True)
        log.info(f"Deleted transcoded video: {transcoded_video}")

    return row, frame_numbers, scores


def hdr_warning(filename: str, hdr_format: str) -> str:
    return (
        f"Warning: {filename} is HDR ({hdr_format}), but the VMAF models were made for SDR video, "
        "so the VMAF scores may not reflect the quality that people see."
    )


def print_dry_run(
    input_video: str,
    folder_name: str,
    comparisons: list[Comparison],
    args: Namespace,
    multiple_inputs: bool,
) -> None:
    """Print the FFmpeg commands that would be executed for input_video without running them."""
    output_folder = get_output_folder(folder_name, args, multiple_inputs, create=False)
    reference_video: str | Path = input_video
    line()
    log.info(f"Dry run for {input_video} (output folder: {output_folder}):")
    if args.transcode_length:
        reference_video = (
            output_folder / f"{Path(input_video).stem} [{args.transcode_length:g}s].mkv"
        )
        log.info(f"  [cut] Would create {reference_video} (first {args.transcode_length:g}s)")
    elif args.interval:
        clip_length = 1 if args.clip_length is None else args.clip_length
        reference_video = output_folder / "Overview_Video.mkv"
        log.info(
            f"  [overview] Would create {reference_video} "
            f"({clip_length}s clips every {args.interval}s)"
        )

    for comparison in comparisons:
        folder = output_folder / comparison.name
        transcoded_video = folder / f"{comparison.name}.mkv"
        json_path = folder / "per_frame_metrics.json"
        transcode_cmd = build_transcode_command(
            reference_video, comparison.encoder, comparison.encoder_options, transcoded_video, args
        )
        vmaf_cmd = build_quality_metrics_command(
            reference_video, transcoded_video, json_path, None, args
        )
        log.info(f"\n  [{comparison.label}] Transcode:")
        log.info(f"    {shlex.join(transcode_cmd)}")
        log.info(f"  [{comparison.label}] Quality metrics:")
        log.info(f"    {shlex.join(vmaf_cmd)}")


def process_video(
    input_video: str,
    folder_name: str,
    comparisons: list[Comparison],
    args: Namespace,
    multiple_inputs: bool,
) -> None:
    if args.dry_run:
        print_dry_run(input_video, folder_name, comparisons, args, multiple_inputs)
        return

    filename = Path(input_video).name
    metrics = enabled_metrics(args)

    line()
    log.info(f"Here's some information about {filename}:")
    info = probe(input_video)
    if get_video_stream(info) is None:
        exit_program(f"{input_video} does not contain a video stream.")
    # When -t or --interval will create a shorter reference video, avoid scanning every packet of
    # the potentially huge original file just to report its bitrate in the Original Video row.
    will_shorten_reference = bool(args.transcode_length or args.interval)
    original_row, original_frame_count = video_row(
        "Original Video",
        input_video,
        info,
        args,
        scan_packets=not will_shorten_reference,
    )
    rows = [original_row]
    log.info(f"Frame rate: {get_frame_rate(info)} FPS")
    for stream in info["streams"]:
        log.info(
            f"Stream {stream['index']} | {stream['codec_type']} | "
            f"Codec: {stream.get('codec_long_name', 'N/A')}"
        )
    hdr_format = get_hdr_format(info)
    if hdr_format:
        log.warning(hdr_warning(filename, hdr_format))
    line()

    if args.video_filters:
        log.info(f"The following filter(s) will be used:\n{args.video_filters}")
        line()

    output_folder = get_output_folder(folder_name, args, multiple_inputs)

    # The reference video is what gets transcoded and what the transcodes are compared against.
    reference_video: str | Path = input_video
    if args.transcode_length:
        reference_video = cut_video(
            input_video, output_folder, args.transcode_length, skip_existing=args.skip_transcoding
        )
    if args.interval:
        log.info("Overview Mode activated.")
        clip_length = 1 if args.clip_length is None else args.clip_length
        reference_video = create_overview_video(
            input_video,
            output_folder,
            args.interval,
            clip_length,
            skip_existing=args.skip_transcoding,
            info=info,
        )

    if reference_video != input_video:
        # The transcodes are made from the cut or overview video, so their size should be
        # compared with it rather than with the whole original video.
        reference_info = probe(reference_video)
        reference_row, reference_frame_count = video_row(
            "Reference Video", reference_video, reference_info, args
        )
        rows.append(reference_row)
        reference_size = reference_row.size
    else:
        reference_info = info
        reference_frame_count = original_frame_count
        reference_size = original_row.size

    if reference_frame_count is None:
        reference_frame_count = count_video_frames(reference_video)

    first_column = "Combination" if args.combinations else args.parameter.lstrip("-")
    title = f"Video Quality Metrics: {filename}"
    report_path = output_folder / "report.html"

    def write_results(
        mean_vmaf_graph: str | None = None, bitrate_vmaf_graph: str | None = None
    ) -> None:
        write_report(
            report_path,
            title,
            first_column,
            metrics,
            rows,
            get_notes(filename, rows, hdr_format, args),
            mean_vmaf_graph,
            args.decimal_places,
            bitrate_vmaf_graph=bitrate_vmaf_graph,
        )

    reference_resolution = get_resolution(reference_video, args.video_filters, info=reference_info)
    log.info(f"Comparing: {', '.join(c.label for c in comparisons)}")
    transcode_data: list[tuple[ResultRow, list[int], dict[str, list[float]]]] = []
    for comparison in comparisons:
        row, frame_numbers, scores = run_comparison(
            comparison,
            reference_video,
            reference_size,
            reference_frame_count,
            reference_resolution,
            output_folder,
            metrics,
            args,
        )
        rows.append(row)
        transcode_data.append((row, frame_numbers, scores))
        # Write the results after each comparison so that they are kept if the program stops.
        write_results()

    # Plot per-frame graphs in a single pass once all comparisons finish, using shared y-axis
    # bounds when comparing 2+ transcodes so curves are directly comparable without plotting twice.
    use_shared_y = len(transcode_data) >= 2
    for metric in metrics:
        y_limits = (
            compute_shared_y_limits(
                metric, [score for _, _, scores in transcode_data for score in scores[metric]]
            )
            if use_shared_y
            else None
        )
        for row, frame_numbers, scores in transcode_data:
            row.per_frame_graphs[metric] = plot_per_frame_graph(
                metric,
                frame_numbers,
                scores[metric],
                f"{row.mean_scores[metric]:.{args.decimal_places}f}",
                args.n_subsample,
                y_limits=y_limits,
            )

    transcodes = [row for row in rows if row.is_transcode]
    mean_vmaf_graph = plot_mean_vmaf_graph(
        first_column,
        [row.label for row in transcodes],
        [row.mean_scores["VMAF"] for row in transcodes],
        args.decimal_places,
    )
    bitrate_vmaf_graph = plot_bitrate_vs_vmaf_graph(rows, args.decimal_places)
    write_results(mean_vmaf_graph, bitrate_vmaf_graph)

    notes = get_notes(filename, rows, hdr_format, args)
    if args.csv:
        csv_path = output_folder / "results.csv"
        export_csv(csv_path, first_column, metrics, rows, args.decimal_places)
        log.info(f"Saved CSV results to {csv_path}")
    if args.json:
        json_out_path = output_folder / "results.json"
        export_json(json_out_path, first_column, metrics, rows, notes)
        log.info(f"Saved JSON results to {json_out_path}")

    line()
    log.info(f"Open {report_path} in a web browser to see the results.")

    if args.print:
        print_results(
            first_column,
            metrics,
            rows,
            notes,
            args.decimal_places,
        )


def main() -> None:
    if len(sys.argv) == 1:
        print('For details about the available arguments, enter "python main.py -h"')
        return

    args = parser.parse_args()
    if args.combinations and (args.parameter or args.values):
        parser.error(
            "You cannot use combinations (-c) together with -p/--parameter or -v/--values."
        )
    if not args.combinations and not (args.parameter and args.values):
        parser.error(
            "You must specify either combinations (-c) or a parameter (-p) and values (-v)."
        )
    if args.phone_model and args.four_k_model:
        # The phone model is a transform defined in the default model file, which the 4K
        # model file does not have.
        parser.error("You cannot use --phone-model together with --4k-model.")
    if args.neg_model and args.four_k_model:
        parser.error("You cannot use --neg-model together with --4k-model.")
    if args.transcode_length and args.interval:
        parser.error("You cannot use -t/--transcode-length together with Overview Mode.")
    if args.clip_length is not None and not args.interval:
        parser.error("-cl/--clip-length can only be used with Overview Mode (--interval).")
    clip_length = 1 if args.clip_length is None else args.clip_length
    if args.interval and clip_length > args.interval:
        # The clips would overlap, so some frames would be in the overview video twice.
        parser.error(
            f"The clip length ({clip_length}s) may not be longer than the interval "
            f"({args.interval}s)."
        )

    try:
        comparisons = get_comparisons(args)
    except ValueError as error:
        parser.error(str(error))

    # The input can be a file path or a glob pattern.
    input_path = Path(args.input_video)
    if input_path.is_file():
        input_videos = [args.input_video]
    else:
        # recursive=True makes "**" match any number of subfolders, e.g. "videos/**/*.mp4".
        input_videos = sorted(
            path for path in glob.glob(args.input_video, recursive=True) if Path(path).is_file()
        )
    if not input_videos:
        parser.error(f"No file(s) found at the specified path or glob pattern: {args.input_video}")

    setup_logging()
    line()
    log.info("Video Quality Metrics")
    log.info(f"Version Date: {VERSION_DATE}")

    if args.av1_cpu_used is not None and "libaom-av1" not in get_encoders(args):
        log.warning("Warning: --av1-cpu-used is ignored unless libaom-av1 is selected with -e.")

    if not args.dry_run:
        check_ffmpeg()

    folder_names = get_folder_names(input_videos)
    try:
        for input_video in input_videos:
            process_video(
                input_video, folder_names[input_video], comparisons, args, len(input_videos) > 1
            )
    except KeyboardInterrupt:
        line()
        log.error("Interrupted by user. Exiting.")
        sys.exit(130)


if __name__ == "__main__":
    main()
