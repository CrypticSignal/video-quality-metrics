# Benchmarks

Reproducible micro-benchmarks and recorded results validating performance optimizations in Video
Quality Metrics. All scripts default to `../ForBiggerFun.mp4` and accept `-i <video>` to test your
own footage.

## Contents

| File | Description |
| --- | --- |
| `RESULTS.md` | Recorded benchmark results from running all scripts on `ForBiggerFun.mp4`. |
| `benchmark_overview_codecs.py` | Encode speed, decode speed, file size, and `framemd5` bit-exactness of lossless codecs (`ffv1`, `utvideo`, `ffvhuff`) for Overview Mode. |
| `benchmark_overview_parallel.py` | Sequential vs. parallel (`ThreadPoolExecutor`) Overview Mode clip extraction across codecs. |
| `benchmark_plotting.py` | Single-pass vs. double-pass per-frame Matplotlib rendering and figure layout modes. |
| `benchmark_ffprobe_and_resolution.py` | Reading resolution from `probe()` vs. spawning `ffmpeg -vf showinfo`, packet-scanning vs. metadata bitrate lookup, and writing `vqm_settings.json` sidecar vs. rewriting `per_frame_metrics.json`. |
| `benchmark_libvmaf_metrics.py` | Effect of `--disable-psnr` and `--disable-ssim` on `libvmaf` filter execution time. |

## Running

```bash
python benchmarks/benchmark_overview_codecs.py
python benchmarks/benchmark_overview_parallel.py
python benchmarks/benchmark_plotting.py
python benchmarks/benchmark_ffprobe_and_resolution.py
python benchmarks/benchmark_libvmaf_metrics.py
```
