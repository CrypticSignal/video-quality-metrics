# Benchmark Results

Recorded on Ubuntu 24.04 (FFmpeg 6.1.1, Python 3.12) using `ForBiggerFun.mp4` (1280×720, 24 FPS,
60s, 12.9 MB). Absolute timings vary by hardware, video resolution, and duration; relative speedups
grow larger on longer or higher-resolution footage.

## 1. Overview Mode Lossless Codecs (`benchmark_overview_codecs.py`)

Input: full `ForBiggerFun.mp4` (60s, 1,440 frames, 12.92 MB). Every codec was verified bit-exact via
`framemd5`.

| Codec | Encode | Decode | Size | Size Increase | Bit-Exact |
| --- | ---: | ---: | ---: | ---: | :---: |
| `ffv1 -level 3` (previous default) | 18.572s | 10.786s | 229.58 MB | +1677.3% | Yes |
| `ffv1 -level 3 -coder 0 -slices 16` | 15.202s | 10.161s | 230.80 MB | +1686.7% | Yes |
| `ffv1 -level 3 -coder 1 -slices 16` | 18.479s | 14.506s | 206.46 MB | +1498.3% | Yes |
| **`utvideo`** | **5.176s** | **1.931s** | 496.62 MB | +3744.6% | **Yes** |
| `ffvhuff` | 6.577s | 3.551s | 636.15 MB | +4824.7% | Yes |

**Takeaway:** `utvideo` is **3.6× faster to encode** and **5.6× faster to decode** than `ffv1 -level 3`
(important because `Overview_Video.mkv` is decoded twice per comparison: once during transcoding and
once during `libvmaf`). VQM uses `utvideo` for standard 8-bit SDR pixel formats and falls back to
`ffv1 -level 3 -coder 0 -slices 16` for 10-bit/12-bit, HDR, full-range, odd-dimension inputs, or
when free disk space is tight.

## 2. Overview Mode Parallel Clip Extraction (`benchmark_overview_parallel.py`)

Input: 12 × 1s clips taken every 5s from `ForBiggerFun.mp4`.

| Configuration | Wall Time | Speedup |
| --- | ---: | ---: |
| Sequential `ffv1 -level 3` (previous) | 7.162s | 1.0× |
| Parallel (4) `ffv1 -level 3 -slices 16` | 3.679s | 1.9× |
| Parallel (4) `ffv1 -level 3 -coder 0 -slices 16` | 3.448s | 2.1× |
| **Parallel (4) `utvideo`** | **1.402s** | **5.1×** |

## 3. Matplotlib Per-Frame Graph Plotting (historical)

_Note: Matplotlib rendering (`graphs.py` / `benchmark_plotting.py`) was subsequently replaced by
interactive inline HTML5 Canvas charts in `report.py`, eliminating Matplotlib from runtime
dependencies and generating reports in milliseconds._

Simulated 5 comparisons × 3 metrics = 15 graphs, 10,000 frames each.

| Strategy | Wall Time | Speedup |
| --- | ---: | ---: |
| Double pass (plot during loop + re-plot with shared y-axis) | 8.106s | 1.0× |
| **Single pass (deferred to end)** | **3.939s** | **2.06×** |

Layout mode comparison (10 plots × 10,000 frames):

| Layout Mode | Wall Time |
| --- | ---: |
| `tight_layout()` + `bbox_inches="tight"` | 2.346s |
| `layout="constrained"` | 2.253s |
| `tight_layout(rect=(0, 0, 1, 0.93))` | 2.299s |

## 4. FFprobe, Resolution Lookup & Settings Storage (`benchmark_ffprobe_and_resolution.py`)

| Operation | Before | After | Speedup |
| --- | ---: | ---: | ---: |
| Resolution lookup (5 calls) | 646.29 ms (`ffmpeg showinfo`) | **0.11 ms** (`probe()` metadata) | ~6,000× |
| Original video bitrate (`-t` / Overview Mode, 12.9 MB file) | 130.12 ms (full packet scan) | **0.04 ms** (metadata-only) | ~3,000× |
| Saving `vqm_settings` (50,000 frames / 4.4 MB JSON) | 796.86 ms (rewrite full JSON) | **0.28 ms** (sidecar `vqm_settings.json`) | ~2,800× |

*(On multi-gigabyte movies, skipping the full-file packet scan for the unused original video in `-t`/Overview Mode saves tens of seconds, and avoiding rewriting a 50–100+ MB `per_frame_metrics.json` saves several seconds per comparison.)*

## 5. `libvmaf` Feature Flags (`benchmark_libvmaf_metrics.py`)

Input: full `ForBiggerFun.mp4` (1280×720, 60s) compared against a single `libx264` (`-preset veryfast -crf 23`) transcode, with `n_subsample=1` and `n_threads=4` (FFmpeg master with `libvmaf`).

| Configuration | Wall Time | Relative | Overhead |
| --- | ---: | ---: | ---: |
| **`VMAF` only (default)** | **16.987s** | **1.00×** | **+0.0%** |
| `VMAF + PSNR` (`--psnr`) | 17.517s | 1.03× | +3.1% |
| `VMAF + SSIM` (`--ssim`) | 26.237s | 1.54× | +54.5% |
| `VMAF + PSNR + SSIM` (`--psnr --ssim`) | 28.825s | 1.70× | +69.7% |

**Takeaway:** Calculating SSIM (`--ssim`) adds **+54.5%** to `libvmaf` wall time (and **+69.7%** together with `--psnr`, i.e. 1.70× slower than VMAF-only). For this reason, VQM calculates VMAF only by default, and PSNR/SSIM are opt-in via `--psnr` and `--ssim`.
