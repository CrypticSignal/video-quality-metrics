# Video Quality Metrics (VQM)
Uses FFmpeg to benchmark video encoders by comparing VMAF (and optionally PSNR and SSIM) across different encoder settings.

## Quick Links
- [What does VQM produce?](#what-does-vqm-produce)
- [Requirements](#requirements)
- [Usage](#usage)
- [Overview Mode](#overview-mode)
- [Combination Mode](#combination-mode)
- [Available Arguments](#available-arguments)
- [FFmpeg Builds](#ffmpeg-builds)
- [About the model files](#about-the-model-files)
- [Code Structure](#code-structure)
- [Running the Tests](#running-the-tests)

## What does VQM produce?
VQM produces a self-contained HTML report named `report.html`, which you can open in any web browser (when VQM finishes, it prints the path of the report). You can download and open [`example_report/report.html`](example_report/report.html) to see a real report generated from `ForBiggerFun.mp4`.

The report contains:
- A table of the results (see below). The highest VMAF, VMAF (1st Percentile), and (when enabled) PSNR (Y) and SSIM (Y) values are highlighted in green. You can click a column's heading to sort the transcodes by it, or click a transcode row to toggle it in the per-frame explorer.
- Notes underneath the table, such as the codec of the original video, the encoder(s) used to transcode it, the VMAF model and the FFmpeg options used.
- An interactive quality comparison bar chart (switchable between Mean VMAF, 1st Percentile, Min VMAF, and — when enabled — PSNR (Y) and SSIM (Y)). Click a bar to toggle it in the per-frame explorer.
- A Quality vs. Trade-off scatter plot comparing Mean VMAF against File Size or Encode Time, with a Pareto-optimal frontier curve. Click a point to toggle it in the per-frame explorer.
- An interactive Per-Frame Explorer (starts with nothing selected by default) where you can select transcodes to overlay on the same axes, hover for per-frame scores and timestamps, drag/scroll to zoom into dips, or jump straight to the worst-scoring frame (supports VMAF and, when enabled with `--psnr` / `--ssim`, PSNR (Y) and SSIM (Y)).

All data and interactive charts are embedded directly in `report.html` (no external dependencies or internet connection required), so it remains a single file that you can share. You can also pass `--csv` and/or `--json` to save machine-readable `results.csv` / `results.json` files in the output folder.

The table contains the following for the original video and each encoder setting:
- Parameter value or combination
- Time taken to transcode the video (seconds)
- Size of the video
- Video bitrate
- Mean [Video Multimethod Assessment Fusion (VMAF)](https://github.com/Netflix/vmaf)
- VMAF (1st Percentile) — the score at or below which the worst 1% of frames fall (99% of frames scored at or above it)
- Mean Peak Signal-to-Noise Ratio (PSNR) — optional, enabled with `--psnr`
- Mean Structural Similarity Index (SSIM) — optional, enabled with `--ssim`

Only VMAF is computed by default for faster `libvmaf` execution (see [`benchmarks/RESULTS.md`](benchmarks/RESULTS.md)). When enabled, PSNR and SSIM are computed from the luma (brightness) channel only, so they are labelled "PSNR (Y)" and "SSIM (Y)". VMAF also only uses the luma.

Audio is stream-copied by default (`-c:a copy`) so transcode timing and output sizes reflect video encoding rather than audio re-encoding; you can override this via `--output-options` (e.g. `--output-options="-an"` or `--output-options="-c:a aac -b:a 128k"`).

The VMAF models were made for SDR video. If the input video is HDR (PQ or HLG), VQM warns that the VMAF scores may not reflect the quality that people see.

If you use the `-t` argument or Overview Mode, the table also contains a row for the reference video, i.e. the shorter video that was transcoded.

If you also pass `-P` / `--print`, the same table is printed in the terminal. Here's the terminal output from the same run that generated [`example_report/report.html`](example_report/report.html):
```
┏━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┓
┃ preset         ┃ Time Taken (s) ┃      Size ┃ Video Bitrate ┃   VMAF ┃ VMAF (1st Percentile) ┃
┡━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━┩
│ Original Video │              - │ 12.917 MB │    1.526 Mbps │      - │                     - │
├────────────────┼────────────────┼───────────┼───────────────┼────────┼───────────────────────┤
│ veryslow       │        136.191 │ 11.654 MB │    1.355 Mbps │ 97.359 │                91.691 │
│ slower         │         81.228 │ 12.478 MB │    1.465 Mbps │ 97.408 │                91.729 │
│ slow           │         40.013 │ 12.376 MB │    1.452 Mbps │ 97.324 │                91.772 │
│ medium         │         27.944 │ 12.796 MB │    1.508 Mbps │ 97.484 │                92.014 │
│ fast           │         24.777 │ 13.317 MB │    1.577 Mbps │ 97.451 │                91.787 │
│ faster         │         18.474 │ 13.164 MB │    1.556 Mbps │ 97.247 │                91.181 │
│ veryfast       │         13.407 │ 11.717 MB │    1.364 Mbps │ 95.410 │                86.751 │
│ superfast      │          8.722 │ 16.398 MB │    1.987 Mbps │ 96.817 │                90.920 │
│ ultrafast      │          5.024 │ 24.643 MB │    3.085 Mbps │ 97.989 │                91.922 │
└────────────────┴────────────────┴───────────┴───────────────┴────────┴───────────────────────┘
VMAF values are the mean of the per-frame scores. VMAF (1st Percentile) is the score at or below which
the worst 1% of frames fall (99% of frames scored at or above it). The best values are in green.
Video bitrate confidence = high, method = video packet sizes
Original File: ForBiggerFun.mp4
Original video codec: h264
Transcoded with: libx264
FFmpeg output options: None
VMAF model: vmaf_v0.6.1.json
libvmaf n_subsample: 1
```
_Command used: `python main.py -i ForBiggerFun.mp4 -e libx264 -p preset -v veryslow slower slow medium fast faster veryfast superfast ultrafast -P`_

### Output folder
The results are saved in a folder named after the input video (e.g. `ForBiggerFun_mp4`), unless you specify one with `-o`. It contains:
- `report.html` (and `results.csv` / `results.json` if `--csv` / `--json` are used)
- A subfolder for each encoder parameter value or combination, containing the transcoded video (unless `--delete-transcodes` is used), `per_frame_metrics.json` (libvmaf's per-frame scores), and `vqm_settings.json` (settings metadata used by `-sl` to decide whether cached scores can be reused).
- The reference video (and `overview_settings.json` in Overview Mode), if you use the `-t` argument or Overview Mode.

### Graphs
Here is an example of the interactive Per-Frame VMAF Explorer with two presets overlaid (when `--psnr` / `--ssim` are enabled, metric tabs let you switch between VMAF, PSNR (Y), and SSIM (Y)):

![Per-frame VMAF](example_graphs/Per-frame%20VMAF.png)

Here is an example of the Mean VMAF bar chart (switchable between Mean VMAF, 1st Percentile, Min, and — when enabled — PSNR (Y) and SSIM (Y)):

![Mean VMAF bar chart](example_graphs/Mean%20VMAF%20bar%20chart.png)

Here is an example of the Quality vs. Trade-off scatter plot (switchable between File Size and Encode Time, with a dashed Pareto-optimal frontier curve):

![Quality vs. Trade-off](example_graphs/Quality%20vs%20Trade-off.png)

## Requirements
1. Python **3.10+** installed and in your PATH.
2. `pip install -r requirements.txt --upgrade`
3. FFmpeg and FFprobe installed and in your PATH (or in the same directory as this program). Your build of FFmpeg must support v2.1.1 (or above) of the `libvmaf` filter and the encoders you wish to test.

You can check what your build of FFmpeg supports by running `ffmpeg -buildconf -hide_banner` in the terminal. If `--enable-libvmaf` is not printed, your build of FFmpeg is not sufficient as VQM needs the `libvmaf` filter.

FFmpeg builds that support the `libvmaf` filter can be found in the [FFmpeg Builds](#ffmpeg-builds) section.

## Usage
Specify an input video (`-i`), optionally one or more encoders (`-e`, defaults to `libx264`), and either an FFmpeg encoder parameter (`-p`, e.g. `-p preset`, `-p crf` or `-p quality`) with the values to compare (`-v`), or [Combination Mode](#combination-mode) (`-c`).

If you would like to test VQM without using your own video(s), you can use `ForBiggerFun.mp4`.

Examples:
```bash
# Compare presets using libx264
python main.py -i ForBiggerFun.mp4 -e libx264 -p preset -v veryfast superfast ultrafast

# Compare CRF values across two encoders
python main.py -i ForBiggerFun.mp4 -e libx264 libx265 -p crf -v 22 24 26

# Compare quality levels using a hardware encoder
python main.py -i ForBiggerFun.mp4 -e h264_amf -p quality -v balanced speed quality
```

When VQM finishes, open `report.html` in the output folder to see the results.

## Overview Mode
Overview Mode is activated when the `--interval` argument is specified (with `--clip-length` being optional, defaulting to `1`). The benefit of this mode is especially apparent with long videos, such as movies. It creates a shorter overview video by getting `--clip-length`-second long segments every `--interval` seconds from the original video and concatenating them. As the overview video can be much shorter than the original, the process of transcoding and computing the quality metrics is quicker.

Example: `python main.py -i ForBiggerFun.mp4 -p crf -v 17 18 19 --interval 5 --clip-length 2`

In the example above, an overview video is created by concatenating 2-second-long clips (`--clip-length 2`) every 5s (`--interval 5`) from the original video. In this example, a 60-second video is turned into an overview video that is 24 seconds long (12 clips). Transcoding and computing the quality metrics of a video that is 24 seconds long is quicker than doing so with a 60-second video.

_An alternative method of reducing the execution time of this program is by only using the first x seconds of the original video (you can do this with the `-t` argument), but **Overview Mode** provides a better representation of the whole video._

## Combination Mode
Instead of comparing the quality achieved with various values of one encoder parameter, Combination Mode allows you to compare the quality achieved with a combination of two or more parameters.

To activate Combination Mode, specify the `-c` or `--combinations` argument, followed by a list of combinations you wish to compare. The list of combinations must be surrounded in quotes, and each combination must be separated by a comma.

For example, if you want to compare the quality achieved with:
- The combination of preset `slow` and a CRF value of `24`
- The combination of preset `medium` and a CRF value of `23`

You would run something like:
```bash
python main.py -i "ForBiggerFun.mp4" -e libx265 -c "preset slow crf 24,preset medium crf 23" -P
```
The table produced (in `report.html` and, with `-P`, in the terminal) will look something like this:
```
┏━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Combination            ┃ Time Taken (s) ┃      Size ┃ Video Bitrate ┃   VMAF ┃ VMAF (1st Percentile) ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━┩
│ Original Video         │              - │ 12.917 MB │    1.526 Mbps │      - │                     - │
├────────────────────────┼────────────────┼───────────┼───────────────┼────────┼───────────────────────┤
│ -preset slow -crf 24   │        129.134 │  9.783 MB │    1.106 Mbps │ 97.707 │                92.909 │
│ -preset medium -crf 23 │        105.486 │ 10.023 MB │    1.138 Mbps │ 97.076 │                91.121 │
└────────────────────────┴────────────────┴───────────┴───────────────┴────────┴───────────────────────┘
VMAF values are the mean of the per-frame scores. VMAF (1st Percentile) is the score at or below which
the worst 1% of frames fall (99% of frames scored at or above it). The best values are in green.
```
The report will also contain a graph comparing each combination:

![Combination vs VMAF](example_graphs/Combination%20vs%20VMAF.png)

- Combination Mode can be used alongside Overview Mode.
- You need to decide whether you want to use the regular mode, which compares the quality metrics achieved with various values of **one** particular encoder parameter (using the `-p` and `-v` arguments), OR Combination Mode. You cannot do both.

## Available Arguments
You can see a list of the available arguments with `python main.py -h`:

```
usage: main.py [-h] [--version] [--psnr] [--ssim] [-dp DECIMAL_PLACES]
               -i INPUT_VIDEO [-t TRANSCODE_LENGTH] [-o OUTPUT_FOLDER]
               [-vf VIDEO_FILTERS] [-sl] [-st] [--delete-transcodes] [--csv]
               [--json] [--dry-run] [-d] [-P] [--input-options INPUT_OPTIONS]
               [--output-options OUTPUT_OPTIONS] [--av1-cpu-used <0-8>]
               [-e ENCODER [ENCODER ...]] [-p PARAMETER]
               [-v VALUES [VALUES ...]] [-c COMBINATIONS] [-cl <1-60>]
               [--interval <1-600>] [-n <x>] [--n-threads N_THREADS]
               [--phone-model] [--4k-model] [--neg-model]

Compare VMAF (and optionally PSNR (Y) and SSIM (Y)) across encoder settings.

options:
  -h, --help            show this help message and exit
  --version             show program's version number and exit

General Arguments:
  --psnr                Also calculate PSNR (Y).
  --ssim                Also calculate SSIM (Y) (noticeably slows down libvmaf).
  -dp DECIMAL_PLACES, --decimal-places DECIMAL_PLACES
                        The number of decimal places to use for the data in the table
  -i INPUT_VIDEO, --input-video INPUT_VIDEO
                        Input video. Must be a relative/absolute path or a glob pattern.
                        Use ** to match any number of subfolders, e.g. "videos/**/*.mp4"
                        If the path contains a space, it must be surrounded in double quotes.
  -t TRANSCODE_LENGTH, --transcode-length TRANSCODE_LENGTH
                        Create a lossless version of the original video that is just the first x seconds of the video.
                        This cut version of the original video is what will be transcoded and used as the reference video.
                        You cannot use this option in conjunction with Overview Mode (--interval).
  -o OUTPUT_FOLDER, --output-folder OUTPUT_FOLDER
                        The folder to save the results in. It can be a relative or absolute path, e.g. results/run1
                        If the path contains a space, it must be surrounded in double quotes.
                        If the input is a glob pattern that matches multiple videos, each video's results are saved in a subfolder of this folder.
  -vf VIDEO_FILTERS, --video-filters VIDEO_FILTERS
                        Apply video filter(s) to the original video before calculating quality metrics. Each filter must be separated by a comma.
                        Example: -vf bwdif=mode=0,crop=1920:800:0:140
  -sl, --skip-libvmaf   Skip quality metrics calculation if its output file exists, is newer than the transcoded and reference videos
                        and was calculated with the same settings (metrics, model, -n, -vf and reference options).
  -st, --skip-transcoding
                        Skip transcoding (and reference video creation) if the output file already exists.
  --delete-transcodes   Delete each transcoded video after its quality metrics have been calculated to save disk space.
  --csv                 Also save the results table as results.csv in the output folder.
  --json                Also save the results and notes as results.json in the output folder.
  --dry-run             Print the FFmpeg commands that would be run without executing them.
  -d, --debug           Print debug message and command line.
  -P, --print           Print the metrics table in the terminal.
  --input-options INPUT_OPTIONS
                        Set general FFmpeg input options.
                        Use FFmpeg syntax and wrap it in double quotes. Example:
                        --input-options="-hwaccel d3d11va"
  --output-options OUTPUT_OPTIONS
                        Set general FFmpeg output options.
                        Use FFmpeg syntax and wrap it in double quotes. Examples:
                        --output-options="-c:a aac -b:a 128k"
                        --output-options="-x264-params keyint=123:min-keyint=20"

Encoder Arguments:
  --av1-cpu-used <0-8>  Only applicable if the libaom-av1 (AV1) encoder is chosen. Set the quality/encoding speed tradeoff (default: 5).
                        Lower values mean slower encoding but better quality, and vice-versa.
  -e ENCODER [ENCODER ...], --encoder ENCODER [ENCODER ...]
                        Specify one or more FFmpeg video encoders.
                        Examples: -e libx265, -e libx264 libx265, -e h264_amf, -e libaom-av1
  -p PARAMETER, --parameter PARAMETER
                        The encoder parameter to compare, e.g. preset, crf, quality.
                        Example: -p preset
  -v VALUES [VALUES ...], --values VALUES [VALUES ...]
                        The values of the specified encoder parameter to compare. Must be used alongside the -p option. Examples:
                        Compare presets: -p preset -v slow fast
                        Compare CRF values: -p crf -v 22 23
                        Compare h264_amf quality levels: -p quality -v balanced speed
  -c COMBINATIONS, --combinations COMBINATIONS
                        Use this mode if you want to compare the quality achieved with a combination of two or more parameters.
                        The list of combinations must be surrounded in quotes, and each combination must be separated by a comma.
                        For example, if you want to compare the combination of preset veryslow and CRF 18, with the combination of preset slower and CRF 16:
                        -c 'preset veryslow crf 18,preset slower crf 16'

Overview Mode Arguments:
  -cl <1-60>, --clip-length <1-60>
                        When using Overview Mode, a X seconds long segment is taken from the original video every --interval seconds and these segments are concatenated to create the overview video.
                        Specify a value for X (in the range 1-60, default: 1).
  --interval <1-600>    To activate Overview Mode, this argument must be specified.
                        Overview Mode creates a lossless overview video by grabbing a --clip-length long segment every X seconds from the original video.
                        Specify a value for X (in the range 1-600)

VMAF Arguments:
  -n <x>, --n-subsample <x>
                        Set a value for libvmaf's n_subsample option if you only want VMAF/PSNR/SSIM to be calculated for every nth frame.
                        Without this argument, scores will be calculated for every frame.
  --n-threads N_THREADS
                        Specify the number of threads to use when calculating VMAF
  --phone-model         Enable VMAF phone model
  --4k-model            Use the VMAF 4K model, which predicts the quality of video viewed on a 4K display.
                        It cannot be used with --phone-model or --neg-model.
  --neg-model           Use the VMAF NEG (No Enhancement Gain) model (vmaf_v0.6.1neg.json), recommended for encoder comparisons.
                        It cannot be used with --4k-model.
```

## FFmpeg Builds
For convenience, below are links to FFmpeg builds that support the `libvmaf` filter.

**Windows:** https://www.gyan.dev/ffmpeg/builds/ffmpeg-git-essentials.7z

**macOS:** https://evermeet.cx/ffmpeg - download both ffmpeg and ffprobe and add the binaries to your PATH.

Alternatively, you can install FFmpeg using Homebrew - `brew install ffmpeg`

**Linux (kernels 3.2.0+):** https://github.com/BtbN/FFmpeg-Builds/releases (or https://johnvansickle.com/ffmpeg — download the _git master_ build).

## About the model files
Three model files are provided: `vmaf_v0.6.1.json`, `vmaf_v0.6.1neg.json`, and `vmaf_4k_v0.6.1.json`. There is also the phone model that can be enabled by using the `--phone-model` argument.

This program uses the `vmaf_v0.6.1.json` model file by default, which is "based on the assumption that the viewers sit in front of a 1080p display in a living room-like environment with the viewing distance of 3x the screen height (3H)."

The NEG (No Enhancement Gain) model (`vmaf_v0.6.1neg.json`, enabled with `--neg-model`) disables enhancement gain so sharpening or preprocessing artifacts cannot inflate scores, making it Netflix's recommended model for comparing video encoders.

The phone model was created because the original model "did not accurately reflect how a viewer perceives quality on a phone. In particular, due to smaller screen size and longer viewing distance relative to the screen height (>3H), viewers perceive high-quality videos with smaller noticeable differences. For example, on a mobile phone, there is less distinction between 720p and 1080p videos compared to other devices. With this in mind, we trained and released a VMAF phone model."

The 4K model (`vmaf_4k_v0.6.1.json`) "predicts the subjective quality of video displayed on a 4K TV and viewed from a distance of 1.5H. A viewing distance of 1.5H is the maximum distance for the average viewer to appreciate the sharpness of 4K content. The 4K model is similar to the default model in the sense that both models capture quality at the critical angular frequency of 1/60 degree/pixel. However, the 4K model assumes a wider viewing angle, which affects the foveal vs peripheral vision that the subject uses."

The source of the quoted text, plus additional information about VMAF (such as the correct way to compute VMAF), can be found [here](https://netflixtechblog.com/vmaf-the-journey-continues-44b51ee9ed12).

**Notes:**
- If you are comparing encoders or tuning encoder settings, consider adding `--neg-model` to avoid enhancement-gain bias.

- If you are transcoding a video that will be viewed on a mobile phone, you can add the `--phone-model` argument which will enable the [phone model](https://github.com/Netflix/vmaf/blob/master/resource/doc/models.md/#predict-quality-on-a-cellular-phone-screen).

- If you are transcoding a video that will be viewed on a 4K display, the default model (`vmaf_v0.6.1.json`) is fine if you are only interested in relative VMAF scores, i.e. the score differences between different encoder settings, but if you are interested in absolute scores, it may be better to use the 4K model file which predicts the subjective quality of video displayed on a 4K screen at a distance of 1.5x the height of the screen. To use the 4K model, add the `--4k-model` argument. It cannot be used together with `--phone-model` or `--neg-model`.

## Code Structure
| File / Folder | Purpose |
| --- | --- |
| `main.py` | Entry point. Validates the arguments, then for each input video: transcodes it with each parameter value/combination, computes the quality metrics and writes the results. |
| `args.py` | The command line arguments. |
| `reference_video.py` | Optionally creates a shorter reference video (`-t` or Overview Mode). |
| `ffmpeg_tasks.py` | The FFmpeg commands that transcode the video and run libvmaf. |
| `metrics.py` | Reads per-frame scores from libvmaf's JSON log and computes summary stats (1st Percentile, harmonic mean). |
| `video_info.py` | Uses FFprobe to inspect streams, duration, frame rate, resolution, HDR format, frame count, and video bitrate. |
| `results.py` | The rows of the results table, terminal printing (`-P`), and CSV/JSON exports (`--csv`, `--json`). |
| `report.py` | Writes the self-contained interactive HTML report (`report.html`) with inline Canvas charts. |
| `utils.py` | Logging and formatting helpers. |
| `tests.py` | The unit and end-to-end tests. See [Running the Tests](#running-the-tests). |
| `vmaf_models/` | Bundled VMAF model files (`vmaf_v0.6.1.json`, `vmaf_v0.6.1neg.json`, `vmaf_4k_v0.6.1.json`). |
| `benchmarks/` | Micro-benchmark scripts and recorded results (`benchmarks/RESULTS.md`). |
| `example_graphs/` | Dark mode screenshots of the interactive report charts used in this README. |
| `example_report/` | Example self-contained `report.html` generated from `ForBiggerFun.mp4`. |

## Running the Tests
```bash
python -m unittest tests -v
```
The end-to-end tests run VQM on `ForBiggerFun.mp4` in each mode and check the results. They need an FFmpeg build with the libvmaf filter, and take about a minute. If your FFmpeg doesn't have libvmaf, they are skipped and only the quicker tests run.

The tests also run on GitHub Actions for every pull request and every push to `master`, with an FFmpeg build that has libvmaf.
