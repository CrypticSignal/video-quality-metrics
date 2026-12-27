"""Tests for Video Quality Metrics. Run them with: python -m unittest tests -v

The end-to-end tests run main.py on ForBiggerFun.mp4, so they need FFmpeg with the libvmaf
filter. They are skipped if FFmpeg doesn't have it. The other tests only need the requirements.
"""

import base64
import csv
import gzip
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from ffmpeg_tasks import build_quality_metrics_command, build_transcode_command
from main import (
    get_comparisons,
    get_folder_names,
    get_notes,
    load_reusable_scores,
    reason_to_recalculate,
    save_settings,
    settings_path_for,
)
from metrics import harmonic_mean_score, percentile
from reference_video import (
    create_overview_video,
    estimate_overview_size_bytes,
    overview_codec_options,
)
from report import encode_per_frame_data, write_report
from results import (
    ResultRow,
    describe_bitrate_sources,
    export_csv,
    export_json,
    get_columns,
    is_best,
)
from utils import format_si
from video_info import (
    get_frame_rate,
    get_frame_rate_value,
    get_hdr_format,
    get_resolution_from_info,
    get_video_bitrate_and_frames,
    get_video_stream,
    probe,
)

REPO_FOLDER = Path(__file__).parent
VIDEO = REPO_FOLDER / "ForBiggerFun.mp4"


def run_main(*arguments: str) -> subprocess.CompletedProcess:
    """Run main.py with the arguments. Its output (stdout and stderr) is in .stdout."""
    return subprocess.run(
        [sys.executable, str(REPO_FOLDER / "main.py"), *arguments],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        # On Windows, Python writes to a pipe in the legacy cp1252 encoding by default, which
        # can't write some of the characters in the progress bars (e.g. "✓"). UTF-8 mode can.
        env={**os.environ, "PYTHONUTF8": "1"},
        encoding="utf-8",
    )


def ffmpeg_has_libvmaf() -> bool:
    """Return whether FFmpeg is installed and has the libvmaf filter."""
    try:
        filters = subprocess.run(
            ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True
        ).stdout
    except OSError:
        return False
    return any(line.split()[1:2] == ["libvmaf"] for line in filters.splitlines())


class TestComparisons(unittest.TestCase):
    """How the -p/-v and -c arguments are turned into the encoder options to compare."""

    def test_parameter_mode(self):
        """-p crf -v 23 24 gives one comparison per value, e.g. "-crf 23"."""
        args = Namespace(
            combinations=None, encoder="libx264", parameter="crf", values=["23", "24"]
        )
        comparisons = get_comparisons(args)
        self.assertEqual([c.label for c in comparisons], ["23", "24"])
        self.assertEqual(comparisons[0].encoder, "libx264")
        self.assertEqual(comparisons[0].encoder_options, ["-crf", "23"])
        self.assertEqual(comparisons[0].name, "libx264_crf_23")

    def test_leading_dashes_are_normalised(self):
        """Leading dashes on parameter names (e.g. -p -crf or -c '-preset slow') are accepted."""
        args = Namespace(combinations=None, encoder=["libx264"], parameter="-crf", values=["23"])
        comparisons = get_comparisons(args)
        self.assertEqual(comparisons[0].encoder_options, ["-crf", "23"])

        combo_args = Namespace(combinations="-preset slow -crf 24", encoder=["libx264"])
        combo = get_comparisons(combo_args)
        self.assertEqual(combo[0].encoder_options, ["-preset", "slow", "-crf", "24"])
        self.assertEqual(combo[0].label, "-preset slow -crf 24")

    def test_combination_mode(self):
        """-c gives one comparison per combination, with a "-" added before each option name."""
        args = Namespace(combinations="preset slow crf 24,preset medium crf 23", encoder="libx264")
        comparisons = get_comparisons(args)
        self.assertEqual(
            [c.label for c in comparisons], ["-preset slow -crf 24", "-preset medium -crf 23"]
        )
        self.assertEqual(comparisons[0].encoder_options, ["-preset", "slow", "-crf", "24"])
        self.assertEqual(comparisons[0].name, "libx264_preset_slow_crf_24")

    def test_multiple_encoders(self):
        """Multiple -e encoders prefix labels with the encoder name and use distinct folders."""
        args = Namespace(
            combinations=None, encoder=["libx264", "libx265"], parameter="crf", values=["24"]
        )
        comparisons = get_comparisons(args)
        self.assertEqual([c.label for c in comparisons], ["libx264: 24", "libx265: 24"])
        self.assertEqual([c.encoder for c in comparisons], ["libx264", "libx265"])
        self.assertEqual([c.name for c in comparisons], ["libx264_crf_24", "libx265_crf_24"])

    def test_invalid_combinations_and_collisions(self):
        """Empty combinations, odd token counts and duplicate names raise ValueError."""
        with self.assertRaises(ValueError):
            get_comparisons(Namespace(combinations="preset slow crf 24,", encoder=["libx264"]))
        with self.assertRaises(ValueError):
            get_comparisons(Namespace(combinations="preset slow crf", encoder=["libx264"]))
        with self.assertRaises(ValueError):
            get_comparisons(
                Namespace(
                    combinations=None, encoder=["libx264"], parameter="crf", values=["1.5", "1_5"]
                )
            )

    def test_folder_names_only_use_the_path_when_filenames_clash(self):
        """Videos with the same filename get different folders, so results aren't overwritten."""
        # a/clip.mp4 and b/clip.mp4 have the same filename, so their whole paths are used.
        # other.mp4 is the only video with its filename, so just the filename is used.
        folder_names = get_folder_names(["a/clip.mp4", "b/clip.mp4", "c/other.mp4"])
        self.assertEqual(
            folder_names,
            {"a/clip.mp4": "a/clip.mp4", "b/clip.mp4": "b/clip.mp4", "c/other.mp4": "other.mp4"},
        )


class TestVideoInfoAndCommands(unittest.TestCase):
    """Stream inspection, frame rate parsing, and FFmpeg command construction."""

    def test_attached_pictures_are_ignored(self):
        """Cover art (attached_pic) is skipped so the real video stream is selected."""
        info = {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "mjpeg",
                    "disposition": {"attached_pic": 1},
                    "r_frame_rate": "90000/1",
                },
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "disposition": {"attached_pic": 0},
                    "r_frame_rate": "24000/1001",
                },
            ]
        }
        stream = get_video_stream(info)
        self.assertIsNotNone(stream)
        self.assertEqual(stream["codec_name"], "h264")
        self.assertEqual(get_frame_rate(info), "24000/1001 (23.976)")

    def test_frame_rate_handles_zero_denominator(self):
        """0/0 in r_frame_rate falls back to avg_frame_rate, or N/A if neither is valid."""
        info = {
            "streams": [
                {"codec_type": "video", "r_frame_rate": "0/0", "avg_frame_rate": "30/1"},
            ]
        }
        self.assertEqual(get_frame_rate(info), "30/1 (30.000)")
        self.assertEqual(get_frame_rate_value(info), 30.0)

        bad_info = {"streams": [{"codec_type": "video", "r_frame_rate": "0/0"}]}
        self.assertEqual(get_frame_rate(bad_info), "N/A")
        self.assertIsNone(get_frame_rate_value(bad_info))

    def test_build_transcode_command_defaults_and_overrides(self):
        """Audio is copied by default, and user options override libaom-av1 defaults."""
        base_args = Namespace(input_options=None, output_options=None, av1_cpu_used=None)
        cmd = build_transcode_command(
            "in.mp4", "libx264", ["-crf", "23"], Path("out.mkv"), base_args
        )
        self.assertIn("-c:a", cmd)
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "copy")
        self.assertIn("0:V:0", cmd)

        # User -an or -c:a suppresses the default -c:a copy.
        audio_args = Namespace(input_options=None, output_options="-an", av1_cpu_used=None)
        cmd_an = build_transcode_command(
            "in.mp4", "libx264", ["-crf", "23"], Path("out.mkv"), audio_args
        )
        self.assertNotIn("-c:a", cmd_an)
        self.assertIn("-an", cmd_an)

        # libaom-av1 defaults come before --output-options so user -b:v wins.
        av1_args = Namespace(input_options=None, output_options="-b:v 2M", av1_cpu_used=4)
        cmd_av1 = build_transcode_command(
            "in.mp4", "libaom-av1", ["-crf", "30"], Path("out.mkv"), av1_args
        )
        self.assertLess(cmd_av1.index("-cpu-used"), cmd_av1.index("2M"))
        self.assertEqual(cmd_av1[cmd_av1.index("-cpu-used") + 1], "4")

    def test_get_resolution_from_info_handles_rotation(self):
        """Decoded resolution swaps width/height for 90/-90/270 degree display rotations."""
        normal = {"streams": [{"codec_type": "video", "width": 1920, "height": 1080}]}
        self.assertEqual(get_resolution_from_info(normal), (1920, 1080))

        rotated_90 = {
            "streams": [
                {
                    "codec_type": "video",
                    "width": 1920,
                    "height": 1080,
                    "side_data_list": [{"side_data_type": "Display Matrix", "rotation": 90}],
                }
            ]
        }
        self.assertEqual(get_resolution_from_info(rotated_90), (1080, 1920))

        rotated_neg90 = {
            "streams": [
                {
                    "codec_type": "video",
                    "width": 1280,
                    "height": 720,
                    "side_data_list": [{"side_data_type": "Display Matrix", "rotation": -90}],
                }
            ]
        }
        self.assertEqual(get_resolution_from_info(rotated_neg90), (720, 1280))

        rotated_180 = {
            "streams": [
                {
                    "codec_type": "video",
                    "width": 1920,
                    "height": 1080,
                    "side_data_list": [{"side_data_type": "Display Matrix", "rotation": 180}],
                }
            ]
        }
        self.assertEqual(get_resolution_from_info(rotated_180), (1920, 1080))

        rotated_tag = {
            "streams": [
                {"codec_type": "video", "width": 1920, "height": 1080, "tags": {"rotate": "270"}}
            ]
        }
        self.assertEqual(get_resolution_from_info(rotated_tag), (1080, 1920))

    def test_build_quality_metrics_command_skips_scale_when_not_needed(self):
        """libvmaf filtergraph omits bicubic scale when distorted and reference resolutions match."""
        vmaf_args = Namespace(
            four_k_model=False,
            neg_model=False,
            phone_model=False,
            n_subsample=1,
            n_threads=4,
            psnr=False,
            ssim=False,
            video_filters=None,
        )
        cmd_scaled = build_quality_metrics_command(
            "ref.mkv",
            Path("dist.mkv"),
            Path("metrics.json"),
            (1280, 720),
            vmaf_args,
            scale_distorted=True,
        )
        self.assertIn("scale=1280:720:flags=bicubic,", cmd_scaled[cmd_scaled.index("-lavfi") + 1])

        cmd_unscaled = build_quality_metrics_command(
            "ref.mkv",
            Path("dist.mkv"),
            Path("metrics.json"),
            (1280, 720),
            vmaf_args,
            scale_distorted=False,
        )
        self.assertNotIn("scale=", cmd_unscaled[cmd_unscaled.index("-lavfi") + 1])

    def test_build_quality_metrics_command_psnr_and_ssim_opt_in(self):
        """libvmaf only enables PSNR/SSIM features when --psnr / --ssim are set."""

        def filtergraph(psnr: bool, ssim: bool) -> str:
            vmaf_args = Namespace(
                four_k_model=False,
                neg_model=False,
                phone_model=False,
                n_subsample=1,
                n_threads=4,
                psnr=psnr,
                ssim=ssim,
                video_filters=None,
            )
            cmd = build_quality_metrics_command(
                "ref.mkv",
                Path("dist.mkv"),
                Path("metrics.json"),
                (1280, 720),
                vmaf_args,
                scale_distorted=False,
            )
            return cmd[cmd.index("-lavfi") + 1]

        self.assertNotIn(":feature=", filtergraph(False, False))
        self.assertIn(":feature=name=psnr", filtergraph(True, False))
        self.assertNotIn("float_ssim", filtergraph(True, False))
        self.assertIn(":feature=name=float_ssim", filtergraph(False, True))
        self.assertNotIn("name=psnr", filtergraph(False, True))
        self.assertIn(":feature=name=psnr|name=float_ssim", filtergraph(True, True))

    def test_bitrate_lookup_can_skip_packet_scan(self):
        """scan_packets=False uses stream metadata without invoking ffprobe on packets."""
        info = {
            "format": {"duration": "120.0"},
            "streams": [{"codec_type": "video", "bit_rate": "5000000"}],
        }
        bitrate, source, frames = get_video_bitrate_and_frames(
            "does_not_need_to_exist.mkv", info, decimal_places=3, scan_packets=False
        )
        self.assertEqual(bitrate, 5_000_000)
        self.assertIn("video stream metadata", source or "")
        self.assertIsNone(frames)

    def test_overview_codec_selection(self):
        """Standard 8-bit SDR uses UtVideo; 10-bit, HDR, full-range and odd sizes fall back to FFV1."""
        sdr_8bit = {
            "streams": [
                {
                    "codec_type": "video",
                    "pix_fmt": "yuv420p",
                    "width": 1280,
                    "height": 720,
                    "color_space": "bt709",
                }
            ]
        }
        self.assertEqual(overview_codec_options(sdr_8bit), ["-c:V", "utvideo"])

        hdr_10bit = {
            "streams": [
                {
                    "codec_type": "video",
                    "pix_fmt": "yuv420p10le",
                    "width": 3840,
                    "height": 2160,
                    "color_transfer": "smpte2084",
                }
            ]
        }
        self.assertEqual(
            overview_codec_options(hdr_10bit),
            ["-c:V", "ffv1", "-level", "3", "-coder", "0", "-slices", "16"],
        )

        odd_dims = {
            "streams": [
                {"codec_type": "video", "pix_fmt": "yuv420p", "width": 1281, "height": 720}
            ]
        }
        self.assertIn("ffv1", overview_codec_options(odd_dims))

        full_range = {
            "streams": [
                {
                    "codec_type": "video",
                    "pix_fmt": "yuv420p",
                    "width": 1280,
                    "height": 720,
                    "color_range": "pc",
                }
            ]
        }
        self.assertIn("ffv1", overview_codec_options(full_range))

    def test_overview_disk_space_estimation_and_fallback(self):
        """Tight free disk space switches Overview Mode from UtVideo to FFV1."""
        sdr_1080p = {
            "streams": [
                {
                    "codec_type": "video",
                    "pix_fmt": "yuv420p",
                    "width": 1920,
                    "height": 1080,
                    "avg_frame_rate": "24/1",
                    "color_space": "bt709",
                }
            ]
        }
        # 1920 * 1080 * 1.5 * 24 * 60s = 4,478,976,000 raw bytes; UtVideo ~50% = 2,239,488,000 B.
        utvideo_est = estimate_overview_size_bytes(sdr_1080p, 60.0, "utvideo")
        ffv1_est = estimate_overview_size_bytes(sdr_1080p, 60.0, "ffv1")
        self.assertEqual(utvideo_est, 2_239_488_000)
        self.assertEqual(ffv1_est, 1_119_744_000)

        # Peak UtVideo is 2x estimate; threshold is 50% of free space -> needs 4x estimate free.
        self.assertEqual(
            overview_codec_options(
                sdr_1080p, overview_seconds=60.0, free_disk_bytes=utvideo_est * 4
            ),
            ["-c:V", "utvideo"],
        )
        self.assertIn(
            "ffv1",
            overview_codec_options(
                sdr_1080p, overview_seconds=60.0, free_disk_bytes=utvideo_est * 4 - 1
            ),
        )

        # Invalid dimensions or non-positive duration return None without crashing.
        self.assertIsNone(estimate_overview_size_bytes({"streams": []}, 10.0, "utvideo"))
        self.assertIsNone(estimate_overview_size_bytes(sdr_1080p, 0.0, "utvideo"))


class TestMetricsStats(unittest.TestCase):
    """Percentile and harmonic mean helpers."""

    def test_percentile_and_harmonic_mean(self):
        scores = [80.0, 90.0, 95.0, 100.0]
        self.assertAlmostEqual(percentile(scores, 0), 80.0)
        self.assertAlmostEqual(percentile(scores, 100), 100.0)
        self.assertAlmostEqual(percentile(scores, 50), 92.5)
        self.assertAlmostEqual(percentile([92.0], 1), 92.0)

        self.assertGreater(harmonic_mean_score(scores), 0)
        self.assertEqual(harmonic_mean_score([0.0, 95.0]), 0.0)


class TestResults(unittest.TestCase):
    """How the values in the results table and the notes underneath it are shown."""

    def test_format_si(self):
        """Sizes and bitrates are shown with an SI prefix, e.g. 1.235 MB."""
        # Values below 1000 have no prefix and no decimal places.
        self.assertEqual(format_si(999, "B", 3), "999 B")
        self.assertEqual(format_si(1234567, "B", 3), "1.235 MB")
        self.assertEqual(format_si(1_500_000, "bps", 1), "1.5 Mbps")

    def test_only_the_highest_metric_of_the_transcodes_is_best(self):
        """Only the transcode with the highest VMAF/PSNR/SSIM is highlighted as the best."""
        original = ResultRow("Original Video", "h264", 100, None, None)
        worse = ResultRow("30", "h264", 50, None, None, mean_scores={"VMAF": 90.0})
        better = ResultRow("20", "h264", 80, None, None, mean_scores={"VMAF": 95.0})
        rows = [original, worse, better]
        columns = {column.name: column for column in get_columns("crf", ["VMAF"], 3)}
        size_column, vmaf_column = columns["Size"], columns["VMAF"]

        self.assertTrue(is_best(vmaf_column, better, rows))
        self.assertFalse(is_best(vmaf_column, worse, rows))
        # The original video has no scores, so it is never the best.
        self.assertFalse(is_best(vmaf_column, original, rows))
        # Sizes are never highlighted, because a bigger file isn't better.
        self.assertFalse(is_best(size_column, better, rows))
        # Nothing is the best if there is only one transcode.
        self.assertFalse(is_best(vmaf_column, better, [original, better]))

    def test_is_best_highlights_ties_at_display_precision(self):
        """Rows that display the same rounded highest score are all highlighted as best."""
        row_a = ResultRow("a", "h264", 50, None, None, mean_scores={"SSIM (Y)": 0.9981})
        row_b = ResultRow("b", "h264", 60, None, None, mean_scores={"SSIM (Y)": 0.9984})
        rows = [row_a, row_b]
        ssim_col = {c.name: c for c in get_columns("crf", ["SSIM (Y)"], 3)}["SSIM (Y)"]
        self.assertTrue(is_best(ssim_col, row_a, rows, decimal_places=3))
        self.assertTrue(is_best(ssim_col, row_b, rows, decimal_places=3))

    def test_size_formatting_and_exports(self):
        """Size shows SI-formatted bytes without percentages, and CSV/JSON exports contain expected data."""
        original = ResultRow("Original Video", "h264", 2000, 1_000_000, "confidence = high")
        transcode = ResultRow(
            "23",
            "h264",
            1000,
            500_000,
            "confidence = high",
            transcode_time=1.2345,
            mean_scores={"VMAF": 95.5},
            encoder="libx264",
            vmaf_low=90.1,
            vmaf_min=88.0,
            vmaf_harmonic=95.2,
            reference_size=2000,
        )
        rows = [original, transcode]
        columns = {c.name: c for c in get_columns("crf", ["VMAF"], 3)}
        self.assertEqual(columns["Size"].text(transcode), "1.000 KB")
        self.assertEqual(columns["VMAF (1st Percentile)"].text(transcode), "90.100")

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "results.csv"
            json_path = Path(tmp) / "results.json"
            export_csv(csv_path, "crf", ["VMAF"], rows, 3)
            export_json(json_path, "crf", ["VMAF"], rows, ["note 1"])

            with open(csv_path, encoding="utf-8") as f:
                csv_rows = list(csv.DictReader(f))
            self.assertEqual(len(csv_rows), 2)
            self.assertEqual(csv_rows[1]["VMAF (1st Percentile)"], "90.100")
            self.assertEqual(csv_rows[1]["VMAF Min"], "88.000")

            payload = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["notes"], ["note 1"])
            self.assertAlmostEqual(payload["rows"][1]["size_ratio"], 0.5)
            self.assertAlmostEqual(payload["rows"][1]["vmaf_1pct_low"], 90.1)

    def test_bitrate_sources_are_listed_per_row_only_if_they_differ(self):
        """The note about how the bitrates were found lists each row only if they differ."""
        # If every row's bitrate was found the same way, a single line is enough.
        same = [
            ResultRow("a", "h264", 1, 1, "confidence = high"),
            ResultRow("b", "h264", 1, 1, "confidence = high"),
        ]
        self.assertEqual(describe_bitrate_sources(same), ["Video bitrate confidence = high"])

        # Otherwise each row is listed, so that a less reliable bitrate stands out.
        different = [same[0], ResultRow("b", "h264", 1, 1, "confidence = low")]
        self.assertEqual(
            describe_bitrate_sources(different),
            ["Video bitrate:", "  a: confidence = high", "  b: confidence = low"],
        )


class TestReport(unittest.TestCase):
    """Self-contained interactive HTML report generation and binary per-frame encoding."""

    def test_encode_per_frame_data_roundtrip(self):
        """Per-frame scores round-trip through gzipped Float32 packing for uniform & irregular frames."""
        row_uniform = ResultRow(
            "fast",
            "h264",
            1000,
            500_000,
            None,
            mean_scores={"VMAF": 96.0, "SSIM (Y)": 0.992},
            frame_numbers=[0, 2, 4],
            per_frame_scores={"VMAF": [95.25, 96.5, 96.25], "SSIM (Y)": [0.99, 0.993, 0.993]},
        )
        row_irregular = ResultRow(
            "slow",
            "h264",
            900,
            450_000,
            None,
            mean_scores={"VMAF": 97.0, "SSIM (Y)": 0.995},
            frame_numbers=[0, 1, 5],
            per_frame_scores={"VMAF": [96.0, 97.5, 97.5], "SSIM (Y)": [0.994, 0.995, 0.996]},
        )

        encoded = encode_per_frame_data([row_uniform, row_irregular], ["VMAF", "SSIM (Y)"])
        self.assertIsNotNone(encoded)
        assert encoded is not None

        self.assertEqual(encoded["frameSpecs"][0], {"start": 0, "step": 2, "count": 3})
        self.assertEqual(encoded["frameSpecs"][1], {"frames": [0, 1, 5]})

        raw = gzip.decompress(base64.b64decode(encoded["blob"]))
        floats = struct.unpack(f"<{len(raw) // 4}f", raw)

        offset, length = encoded["series"]["VMAF"][0]
        self.assertEqual(length, 3)
        for actual, expected in zip(floats[offset : offset + length], [95.25, 96.5, 96.25]):
            self.assertAlmostEqual(actual, expected, places=5)

        offset_s, length_s = encoded["series"]["SSIM (Y)"][1]
        for actual, expected in zip(floats[offset_s : offset_s + length_s], [0.994, 0.995, 0.996]):
            self.assertAlmostEqual(actual, expected, places=5)

    def test_write_report_structure_defaults_and_escaping(self):
        """report.html has Size/Time trade-off tabs only, nothing selected by default, and safe JSON."""
        original = ResultRow("Original Video", "h264", 20_000_000, 2_000_000, None)
        reference = ResultRow("Reference Video", "utvideo", 5_000_000, 10_000_000, None)
        t1 = ResultRow(
            "preset </script>",
            "h264",
            1_500_000,
            1_200_000,
            None,
            transcode_time=None,
            mean_scores={"VMAF": 96.5, "PSNR (Y)": 44.2},
            frame_numbers=[0, 1, 2],
            per_frame_scores={"VMAF": [95.0, 97.0, 97.5], "PSNR (Y)": [43.0, 44.5, 45.1]},
            vmaf_low=95.0,
            vmaf_min=95.0,
            vmaf_harmonic=96.48,
        )
        t2 = ResultRow(
            "medium",
            "h264",
            1_800_000,
            1_400_000,
            None,
            transcode_time=12.5,
            mean_scores={"VMAF": 97.5, "PSNR (Y)": 45.0},
            frame_numbers=[0, 1, 2],
            per_frame_scores={"VMAF": [96.0, 98.0, 98.5], "PSNR (Y)": [44.0, 45.2, 45.8]},
            vmaf_low=96.0,
            vmaf_min=96.0,
            vmaf_harmonic=97.48,
        )

        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "report.html"
            write_report(
                report_path,
                "Video Quality Metrics: test</script>.mp4",
                "preset",
                ["VMAF", "PSNR (Y)"],
                [original, reference, t1, t2],
                ["Original File: test.mp4"],
                decimal_places=3,
                fps=24.0,
                n_subsample=1,
            )
            html = report_path.read_text(encoding="utf-8")

        self.assertIn("Mean VMAF", html)
        self.assertIn('data-scatter-x="size"', html)
        self.assertIn('data-scatter-x="time"', html)
        self.assertNotIn('data-scatter-x="bitrate"', html)
        # Nothing selected in the Per-Frame Explorer by default.
        self.assertIn("active: new Set()", html)
        self.assertIn('<strong id="active-count">0</strong>', html)
        # Metric tabs appear for multi-metric reports.
        self.assertIn('data-pf-metric="VMAF"', html)
        self.assertIn('data-pf-metric="PSNR (Y)"', html)
        # No raw </script> inside the embedded JSON payload.
        match = re.search(r'<script id="vqm-data" type="application/json">(.*?)</script>', html)
        self.assertIsNotNone(match)
        assert match is not None
        self.assertNotIn("</script>", match.group(1))
        payload = json.loads(match.group(1))
        self.assertEqual(payload["referenceSize"], 5_000_000)
        self.assertEqual(payload["referenceLabel"], "Reference")
        self.assertEqual(payload["transcodes"][0]["label"], "preset </script>")
        self.assertIsNone(payload["transcodes"][0]["time"])
        self.assertEqual(payload["fps"], 24.0)


class TestNotes(unittest.TestCase):
    """The notes underneath the table."""

    def notes(self, hdr_format: str | None = None, **enabled: bool) -> str:
        """Return the notes as one string, with the default arguments apart from these."""
        args = Namespace(
            transcode_length=None,
            interval=None,
            encoder="libx264",
            output_options=None,
            video_filters=None,
            n_subsample=1,
            psnr=enabled.get("psnr", False),
            ssim=enabled.get("ssim", False),
        )
        return "\n".join(get_notes("clip.mp4", [], hdr_format, args))

    def test_psnr_and_ssim_are_described_as_luma_only(self):
        """The notes say that PSNR (Y) and SSIM (Y) only use the luma, if they're calculated."""
        self.assertNotIn("luma", self.notes())
        self.assertIn(
            "SSIM (Y) is calculated from the luma (brightness) channel only.",
            self.notes(ssim=True),
        )
        self.assertIn(
            "PSNR (Y) and SSIM (Y) are calculated from the luma (brightness) channel only.",
            self.notes(psnr=True, ssim=True),
        )

    def test_hdr_warning(self):
        """HDR videos get a warning, because the VMAF models were made for SDR video."""
        self.assertIn("clip.mp4 is HDR (PQ)", self.notes(hdr_format="PQ"))
        self.assertNotIn("HDR", self.notes())

    def test_hdr_format(self):
        """PQ and HLG are recognised as HDR from FFprobe's color_transfer."""

        def info(color_transfer: str) -> dict:
            return {"streams": [{"codec_type": "video", "color_transfer": color_transfer}]}

        self.assertEqual(get_hdr_format(info("smpte2084")), "PQ")
        self.assertEqual(get_hdr_format(info("arib-std-b67")), "HLG")
        self.assertIsNone(get_hdr_format(info("bt709")))
        # A file without a video stream, or without color_transfer, isn't HDR.
        self.assertIsNone(get_hdr_format({"streams": []}))
        self.assertIsNone(get_hdr_format({"streams": [{"codec_type": "video"}]}))


class TestReusingSavedScores(unittest.TestCase):
    """When -sl reuses the scores saved by a previous run instead of calculating them again."""

    def setUp(self):
        # Each test gets an empty transcoded video in a temporary folder, deleted afterwards.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.video = Path(folder.name) / "video.mkv"
        self.reference = Path(folder.name) / "ref.mkv"
        self.json_path = Path(folder.name) / "per_frame_metrics.json"
        self.video.write_text("")
        self.reference.write_text("")

    def save(self, data: dict, newer_than_video: bool = True, ref_mtime: int = 900) -> None:
        """Save data as the scores file, 10s newer (or older) than the transcoded video."""
        self.json_path.write_text(json.dumps(data))
        # Set the modification times explicitly, because they can be equal if set by writing.
        offset = 10 if newer_than_video else -10
        os.utime(self.json_path, (1000 + offset, 1000 + offset))
        os.utime(self.video, (1000, 1000))
        os.utime(self.reference, (ref_mtime, ref_mtime))

    def reason(self, with_reference: bool = False) -> str | None:
        """Return why the saved scores can't be reused, if the current settings are these."""
        ref = self.reference if with_reference else None
        return reason_to_recalculate(self.json_path, self.video, {"n_subsample": 1}, ref)

    def test_reused_if_newer_and_calculated_with_the_same_settings(self):
        """Scores newer than the transcode and reference, with the same settings, are reused."""
        self.save({"vqm_settings": {"n_subsample": 1}})
        self.assertIsNone(self.reason(with_reference=True))

    def test_not_reused(self):
        """Each reason that the saved scores are calculated again instead of being reused."""
        # Nothing has been saved yet.
        self.assertEqual(self.reason(), "it does not exist")
        # The video was transcoded again after the scores were saved, so they are out of date.
        self.save({"vqm_settings": {"n_subsample": 1}}, newer_than_video=False)
        self.assertEqual(self.reason(), "it is older than the transcoded video")
        # The reference video was updated after the scores were saved.
        self.save({"vqm_settings": {"n_subsample": 1}}, newer_than_video=True, ref_mtime=2000)
        self.assertEqual(self.reason(with_reference=True), "it is older than the reference video")
        # The scores were saved without their settings, e.g. by an older version of VQM.
        self.save({})
        self.assertEqual(self.reason(), "the settings used to calculate it are unknown")
        # The scores were calculated with a different -n value than the current one.
        self.save({"vqm_settings": {"n_subsample": 2}})
        self.assertEqual(self.reason(), "it was calculated with different settings")

    def test_sidecar_settings_reused_and_rejected_without_parsing_metrics(self):
        """Sidecar vqm_settings.json avoids rewriting or unnecessarily parsing per_frame_metrics.json."""
        self.save({"frames": [{"frameNum": 0, "metrics": {"vmaf": 95.0}}]})
        save_settings(self.json_path, {"n_subsample": 1})
        self.assertTrue(settings_path_for(self.json_path).exists())
        # per_frame_metrics.json itself is not modified by save_settings.
        self.assertNotIn("vqm_settings", json.loads(self.json_path.read_text(encoding="utf-8")))

        data, reason = load_reusable_scores(
            self.json_path, self.video, {"n_subsample": 1}, self.reference
        )
        self.assertIsNone(reason)
        self.assertIsNotNone(data)
        self.assertEqual(len(data["frames"]), 1)

        # Even if per_frame_metrics.json is invalid JSON, mismatched sidecar settings reject it first.
        self.json_path.write_text("not-json-at-all", encoding="utf-8")
        os.utime(self.json_path, (1010, 1010))
        data, reason = load_reusable_scores(
            self.json_path, self.video, {"n_subsample": 2}, self.reference
        )
        self.assertIsNone(data)
        self.assertEqual(reason, "it was calculated with different settings")


def ffmpeg_available() -> bool:
    """Return whether ffmpeg and ffprobe are installed."""
    try:
        subprocess.run(["ffmpeg", "-version"], capture_output=True, check=True)
        subprocess.run(["ffprobe", "-version"], capture_output=True, check=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


@unittest.skipUnless(ffmpeg_available(), "FFmpeg/FFprobe not installed")
class TestOverviewCreation(unittest.TestCase):
    """Parallel lossless Overview Mode creation with real FFmpeg."""

    def test_create_overview_video_parallel_utvideo(self):
        """create_overview_video extracts clips in parallel using UtVideo for 8-bit SDR."""
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            info = probe(VIDEO)
            overview = create_overview_video(
                str(VIDEO), out_dir, interval=20, clip_length=1, info=info
            )
            self.assertTrue(overview.exists())
            ov_info = probe(overview)
            stream = get_video_stream(ov_info)
            self.assertIsNotNone(stream)
            self.assertEqual(stream["codec_name"], "utvideo")
            self.assertGreater(float(ov_info["format"]["duration"]), 2.5)

    def test_create_overview_video_falls_back_to_ffv1_when_disk_space_is_tight(self):
        """create_overview_video uses FFV1 when available disk space is tight for UtVideo."""
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            info = probe(VIDEO)
            with patch(
                "reference_video.shutil.disk_usage",
                return_value=Namespace(free=100_000_000),
            ):
                overview = create_overview_video(
                    str(VIDEO), out_dir, interval=20, clip_length=1, info=info
                )
            self.assertTrue(overview.exists())
            ov_info = probe(overview)
            stream = get_video_stream(ov_info)
            self.assertIsNotNone(stream)
            self.assertEqual(stream["codec_name"], "ffv1")


class TestArgumentErrors(unittest.TestCase):
    """Invalid arguments are rejected with an error message.

    These exit before FFmpeg is used, so they don't need FFmpeg.
    """

    def assert_error(self, message: str, *arguments: str) -> None:
        """Check that main.py exits with argparse's error code (2) and the message."""
        result = run_main("-i", str(VIDEO), *arguments)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(message, result.stdout)

    def test_errors(self):
        """Arguments that can't be used together, or are missing, are rejected."""
        # -p without -v (or -c) doesn't say what to compare.
        self.assert_error("You must specify either combinations", "-p", "crf")
        # -c cannot be used together with -p/-v.
        self.assert_error(
            "You cannot use combinations (-c) together with",
            "-c",
            "preset fast crf 23",
            "-p",
            "crf",
            "-v",
            "23",
        )
        # The phone model only exists in the default model file, not the 4K one.
        self.assert_error(
            "--phone-model together with --4k-model",
            "-p",
            "crf",
            "-v",
            "23",
            "--phone-model",
            "--4k-model",
        )
        # --neg-model cannot be combined with --4k-model.
        self.assert_error(
            "--neg-model together with --4k-model",
            "-p",
            "crf",
            "-v",
            "23",
            "--neg-model",
            "--4k-model",
        )
        # -t and Overview Mode are both ways of making a shorter reference video.
        self.assert_error(
            "-t/--transcode-length together with Overview Mode",
            "-p",
            "crf",
            "-v",
            "23",
            "-t",
            "1",
            "--interval",
            "5",
        )
        # -cl without --interval is rejected.
        self.assert_error(
            "-cl/--clip-length can only be used with Overview Mode",
            "-p",
            "crf",
            "-v",
            "23",
            "-cl",
            "2",
        )
        # 3s clips taken every 2s would overlap.
        self.assert_error(
            "may not be longer than the interval",
            "-p",
            "crf",
            "-v",
            "23",
            "--interval",
            "2",
            "-cl",
            "3",
        )
        # Out-of-range --interval gives a concise message rather than listing 600 choices.
        self.assert_error("must be at least 1", "-p", "crf", "-v", "23", "--interval", "0")
        self.assert_error("must be at most 600", "-p", "crf", "-v", "23", "--interval", "601")
        # Malformed combinations and duplicate values are rejected before FFmpeg runs.
        self.assert_error("Empty combination", "-c", "preset fast crf 23,")
        self.assert_error("parameter/value pairs", "-c", "preset fast crf")
        self.assert_error("Duplicate or colliding", "-p", "crf", "-v", "23", "23")

    def test_missing_or_directory_input_video(self):
        """An input path that doesn't exist or is a directory is rejected."""
        result = run_main("-i", "does_not_exist.mp4", "-p", "crf", "-v", "23")
        self.assertEqual(result.returncode, 2)
        self.assertIn("No file(s) found", result.stdout)

        dir_result = run_main("-i", str(REPO_FOLDER), "-p", "crf", "-v", "23")
        self.assertEqual(dir_result.returncode, 2)
        self.assertIn("No file(s) found", dir_result.stdout)

    def test_version_and_dry_run(self):
        """--version prints the version date, and --dry-run prints commands without running."""
        version_result = run_main("--version")
        self.assertEqual(version_result.returncode, 0, version_result.stdout)
        self.assertIn("Video Quality Metrics", version_result.stdout)

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "dry_out"
            dry_result = run_main(
                "-i",
                str(VIDEO),
                "-o",
                str(out_dir),
                "-p",
                "crf",
                "-v",
                "23",
                "--dry-run",
            )
            self.assertEqual(dry_result.returncode, 0, dry_result.stdout)
            self.assertIn("Dry run", dry_result.stdout)
            self.assertIn("-c:v libx264", dry_result.stdout)
            self.assertIn("libvmaf=", dry_result.stdout)
            self.assertFalse(out_dir.exists())


@unittest.skipUnless(ffmpeg_has_libvmaf(), "FFmpeg does not have the libvmaf filter")
class TestEndToEnd(unittest.TestCase):
    """Run the whole program on 1 second of ForBiggerFun.mp4 and check its output."""

    def setUp(self):
        # Each test saves its results in a temporary folder, which is deleted afterwards.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # The space and apostrophe check that paths are escaped correctly for libvmaf.
        self.output_folder = Path(folder.name) / "Sam's results"

    def run_vqm(self, *arguments: str) -> str:
        """Run VQM on ForBiggerFun.mp4, check that it succeeded and return its output."""
        result = run_main("-i", str(VIDEO), "-o", str(self.output_folder), *arguments)
        self.assertEqual(result.returncode, 0, result.stdout)
        return result.stdout

    def assert_scores(self, comparison_name: str, metrics: list[str]) -> None:
        """Check that libvmaf saved a score for each frame, for each of the metrics, and that
        the disabled metrics weren't calculated."""
        json_path = self.output_folder / comparison_name / "per_frame_metrics.json"
        frames = json.loads(json_path.read_text())["frames"]
        self.assertGreater(len(frames), 0)
        disabled_metrics = {"vmaf", "psnr_y", "float_ssim"} - set(metrics)
        for frame in frames:
            # libvmaf also logs other values (e.g. "integer_adm2"), which VQM doesn't use.
            for metric in metrics:
                self.assertIn(metric, frame["metrics"])
            for metric in disabled_metrics:
                self.assertNotIn(metric, frame["metrics"])

    def assert_report(self, *expected_text: str) -> None:
        """Check that report.html has the mean VMAF graph and the expected text."""
        report = (self.output_folder / "report.html").read_text(encoding="utf-8")
        self.assertIn("Mean VMAF", report)
        for text in expected_text:
            self.assertIn(text, report)

    def test_parameter_mode(self):
        """-p crf -v 30 40 compares two CRF values, using the first second of the video (-t 1)."""
        output = self.run_vqm("-p", "crf", "-v", "30", "40", "-t", "1", "-P")
        for crf in ("30", "40"):
            self.assert_scores(f"libx264_crf_{crf}", ["vmaf"])
        # -t 1 cuts the video, so the report has a row for the cut "Reference Video".
        self.assert_report(
            "Reference Video",
            "Only the first 1s was used.",
            "VMAF (1st Percentile)",
        )
        # -P prints the table.
        self.assertIn("Time Taken (s)", output)

    def test_combination_mode(self):
        """-c compares two combinations of presets and CRF values."""
        self.run_vqm("-c", "preset ultrafast crf 30,preset veryfast crf 40", "-t", "1")
        self.assert_scores("libx264_preset_ultrafast_crf_30", ["vmaf"])
        self.assert_scores("libx264_preset_veryfast_crf_40", ["vmaf"])
        self.assert_report("-preset ultrafast -crf 30")

    def test_overview_mode(self):
        """Overview Mode takes a 1s clip every 20s and compares the transcodes of them."""
        self.run_vqm("-p", "crf", "-v", "40", "--interval", "20", "-cl", "1")
        self.assertTrue((self.output_folder / "Overview_Video.mkv").exists())
        self.assert_scores("libx264_crf_40", ["vmaf"])
        self.assert_report("Overview Mode: a 1s clip was taken every 20s.")

    def test_options(self):
        """Opt-in PSNR/SSIM, the 4K model, n_subsample and a video filter, used together."""
        self.run_vqm(
            "-p",
            "crf",
            "-v",
            "40",
            "-t",
            "1",
            "--psnr",
            "--ssim",
            "--4k-model",
            "-n",
            "2",
            "-vf",
            "hflip",
        )
        # PSNR and SSIM are enabled, so VMAF, PSNR, and SSIM are all calculated.
        self.assert_scores("libx264_crf_40", ["vmaf", "psnr_y", "float_ssim"])
        self.assert_report(
            "PSNR (Y)",
            "SSIM (Y)",
            "PSNR (Y) and SSIM (Y) are calculated from the luma (brightness) channel only.",
            "libvmaf n_subsample: 2",
            "Filter(s) applied",
            "vmaf_4k_v0.6.1.json",
        )

    def test_phone_model(self):
        """The phone model works. It is passed to libvmaf as an extra model option."""
        self.run_vqm("-p", "crf", "-v", "40", "-t", "1", "--phone-model")
        self.assert_scores("libx264_crf_40", ["vmaf"])
        self.assert_report("vmaf_v0.6.1.json (phone model)")

    def test_neg_model_and_exports(self):
        """--neg-model works with --csv and --json export."""
        self.run_vqm("-p", "crf", "-v", "35", "40", "-t", "1", "--neg-model", "--csv", "--json")
        self.assert_scores("libx264_crf_35", ["vmaf"])
        self.assert_report("vmaf_v0.6.1neg.json")

        csv_path = self.output_folder / "results.csv"
        json_path = self.output_folder / "results.json"
        self.assertTrue(csv_path.exists())
        self.assertTrue(json_path.exists())
        exported = json.loads(json_path.read_text(encoding="utf-8"))
        transcodes = [r for r in exported["rows"] if r["is_transcode"]]
        self.assertEqual(len(transcodes), 2)
        self.assertIsNotNone(transcodes[0]["vmaf_1pct_low"])

    def test_multi_encoder_and_delete_transcodes(self):
        """Comparing multiple encoders works and --delete-transcodes cleans up output videos."""
        self.run_vqm(
            "-e",
            "libx264",
            "libx265",
            "-c",
            "preset ultrafast crf 35",
            "-t",
            "1",
            "--delete-transcodes",
        )
        self.assert_scores("libx264_preset_ultrafast_crf_35", ["vmaf"])
        self.assert_scores("libx265_preset_ultrafast_crf_35", ["vmaf"])
        self.assertFalse(
            (
                self.output_folder
                / "libx264_preset_ultrafast_crf_35"
                / "libx264_preset_ultrafast_crf_35.mkv"
            ).exists()
        )
        self.assertFalse(
            (
                self.output_folder
                / "libx265_preset_ultrafast_crf_35"
                / "libx265_preset_ultrafast_crf_35.mkv"
            ).exists()
        )
        self.assert_report(
            "libx264: -preset ultrafast -crf 35",
            "libx265: -preset ultrafast -crf 35",
            "Transcoded with: libx264, libx265",
        )

    def test_rotated_video(self):
        """A video with a rotation, e.g. from a phone, is compared at its rotated resolution."""
        # A copy of the first second, stored as 1280x720 with a rotation of 90 degrees. FFmpeg
        # rotates it when decoding, so its frames are 720x1280.
        rotated_video = self.output_folder.parent / "rotated.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-display_rotation",
                "90",
                "-i",
                str(VIDEO),
                "-t",
                "1",
                "-c",
                "copy",
                str(rotated_video),
            ],
            check=True,
        )
        result = run_main(
            "-i", str(rotated_video), "-o", str(self.output_folder), "-p", "crf", "-v", "40"
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assert_scores("libx264_crf_40", ["vmaf"])
        # Both videos are 720x1280 when decoded, so there is no resolution mismatch.
        self.assertNotIn("Warning", result.stdout)

    def test_hdr_video(self):
        """An HDR video is compared as usual, with a warning in the output and the report."""
        # A copy of the first second, labelled as HDR (PQ). Only the label changes, not the
        # pixels, but that is all that VQM checks.
        hdr_video = self.output_folder.parent / "hdr.mkv"
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-i",
                str(VIDEO),
                "-t",
                "1",
                "-map",
                "0:V",
                "-c",
                "copy",
                "-bsf:v",
                "h264_metadata=colour_primaries=9:transfer_characteristics=16:matrix_coefficients=9",
                str(hdr_video),
            ],
            check=True,
        )
        result = run_main(
            "-i", str(hdr_video), "-o", str(self.output_folder), "-p", "crf", "-v", "40"
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("hdr.mkv is HDR (PQ)", result.stdout)
        self.assert_report("hdr.mkv is HDR (PQ)")

    def test_skipping_transcoding_and_reusing_scores(self):
        """-st and -sl reuse the previous run's reference, transcode and scores when valid."""
        # The first run transcodes the video and calculates the scores.
        self.run_vqm("-p", "crf", "-v", "40", "-t", "1")

        # Running again with the same settings reuses the cut reference, transcode, and scores.
        output = self.run_vqm("-p", "crf", "-v", "40", "-t", "1", "-st", "-sl")
        self.assertIn("Skipping reference video cut", output)
        self.assertIn("Skipping transcoding", output)
        self.assertIn("Skipping quality metrics calculation", output)

        # The scores are recalculated if the settings change.
        output = self.run_vqm("-p", "crf", "-v", "40", "-t", "1", "-st", "-sl", "--psnr")
        self.assertIn("calculated with different settings", output)
        self.assert_scores("libx264_crf_40", ["vmaf", "psnr_y"])


if __name__ == "__main__":
    unittest.main()
