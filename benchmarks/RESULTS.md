# Benchmark Results

Recorded on Ubuntu 24.04 (FFmpeg 6.1.1, Python 3.12) using `ForBiggerFun.mp4` (1280×720, 24 FPS,
60s, 12.9 MB). Absolute timings vary by hardware, video resolution, and duration; relative speedups
grow larger on longer or higher-resolution footage.

## 1. Overview Mode Lossless Codecs (`benchmark_overview_codecs.py`)

Input: first 5s (120 frames) of `ForBiggerFun.mp4`. Every codec was verified bit-exact via
`framemd5`.

| Codec | Encode | Decode | Size | Bit-Exact |
| --- | ---: | ---: | ---: | :---: |
| `ffv1 -level 3` (previous default) | 1.614s | 0.893s | 19.92 MB | Yes |
| `ffv1 -level 3 -coder 0 -slices 16` | 1.322s | 0.846s | 20.05 MB | Yes |
| `ffv1 -level 3 -coder 1 -slices 16` | 1.516s | 1.205s | 17.95 MB | Yes |
| **`utvideo`** | **0.471s** | **0.225s** | 43.15 MB | **Yes** |
| `ffvhuff` | 0.451s | 0.355s | 53.99 MB | Yes |

**Takeaway:** `utvideo` is **3.4× faster to encode** and **4.0× faster to decode** than `ffv1 -level 3`
(important because `Overview_Video.mkv` is decoded twice per comparison: once during transcoding and
once during `libvmaf`). VQM uses `utvideo` for standard 8-bit SDR pixel formats and falls back to
`ffv1 -level 3 -coder 0 -slices 16` for 10-bit/12-bit, HDR, full-range, or odd-dimension inputs.

## 2. Overview Mode Parallel Clip Extraction (`benchmark_overview_parallel.py`)

Input: 12 × 1s clips taken every 5s from `ForBiggerFun.mp4`.

| Configuration | Wall Time | Speedup |
| --- | ---: | ---: |
| Sequential `ffv1 -level 3` (previous) | 7.162s | 1.0× |
| Parallel (4) `ffv1 -level 3 -slices 16` | 3.679s | 1.9× |
| Parallel (4) `ffv1 -level 3 -coder 0 -slices 16` | 3.448s | 2.1× |
| **Parallel (4) `utvideo`** | **1.402s** | **5.1×** |

## 3. Matplotlib Per-Frame Graph Plotting (`benchmark_plotting.py`)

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

| Configuration | Wall Time | Speedup | Time Saved |
| --- | ---: | ---: | ---: |
| `VMAF + PSNR + SSIM` (default) | 28.825s | 1.00× | 0.0% |
| `VMAF + SSIM` (`--disable-psnr`) | 26.237s | 1.10× | 9.0% |
| `VMAF + PSNR` (`--disable-ssim`) | 17.517s | 1.65× | 39.2% |
| **`VMAF` only (`--disable-psnr --disable-ssim`)** | **16.987s** | **1.70×** | **41.1%** |

**Takeaway:** Disabling SSIM (`--disable-ssim`) accounts for the vast majority of the speedup (**1.65× faster**, saving **39.2%** of `libvmaf` wall time), while also disabling PSNR (`--disable-psnr`) brings total speedup to **1.70×** (**41.1%** saved).
