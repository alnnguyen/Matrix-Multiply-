# mm-bench: Optimizing Matrix Multiplication on a CPU

A hands-on CPU performance study in C on Linux: implement matrix multiplication several ways, benchmark it reproducibly, profile it to find the bottleneck, and optimize it step by step.

**Result:** at N=1024, from **5.1 s to 0.044 s (about 120× faster, 0.4 → 49 GFLOP/s)** with identical results. Each step targeted a different bottleneck: memory access order, compiler vectorization, cache tiling, then multithreading.

![Version comparison](results/versions_n1024_O3.png)

---

## Goal

Understand *why* the same computation can run at very different speeds on the same CPU, and practice a disciplined performance workflow: **enable → benchmark → characterize/profile → optimize → document.**

## System and setup

| | |
|---|---|
| CPU | Intel Xeon 6724P (Xeon 6), virtual machine |
| Cores | 8 vCPUs (1 socket × 8 cores × 1 thread; SMT not exposed) |
| L3 cache | 72 MB (shared) |
| OS | Linux (Oregon State University FLIP server, shared with other users) |
| Compiler | GCC (exact version in `results/system_info.txt`) |
| Load during runs | Load average ≈ 4.5 of 8 vCPUs from other users |

Full hardware details (`lscpu`, compiler version, date, host) are saved automatically to `results/system_info.txt` on every benchmark run.

## Implementations (`src/mm.c`)

All versions compute C = A × B on N×N `double` matrices, stored **row-major in flat 1D arrays** (element (i, j) is at `i*N + j`).

| Version | Idea |
|---|---|
| `ijk` | Textbook triple loop. Inner loop walks **down a column of B** (stride N), so it misses the cache on almost every access. |
| `ikj` | Same math, loops reordered. Inner loop walks **along rows of B and C** (stride 1), so each 64-byte cache line is fully used and the compiler can vectorize. |
| `tiled` | Cache blocking: ikj applied to T×T tiles so blocks of A, B and C are reused while they're still in fast cache (default T = 64). |
| `omp` | ikj parallelized with OpenMP (`#pragma omp parallel for` on the outer `i` loop). Each thread computes different rows of C, so there are no shared writes and no locks. |

Each build is compiled three ways (see `Makefile`):

| Build | Flags |
|---|---|
| `mm_O0` | `-O0 -fopenmp` (no optimization) |
| `mm_O2` | `-O2 -fopenmp` (standard optimization) |
| `mm_O3` | `-O3 -march=native -fopenmp` (aggressive optimization + CPU-specific SIMD) |

## Method

- **Correctness first:** every run prints a checksum (sum of C). All versions produce identical checksums for each N.
- **Fair inputs:** fixed random seed (`srand(42)`), so every version multiplies the same data.
- **Timing:** `clock_gettime(CLOCK_MONOTONIC)` around the multiply only (allocation and setup excluded).
- **Repetition:** every configuration runs **5 times**; results report the **median**, with min/max as error bars. A single run is not a result: on this shared server, run-to-run spread was up to ~20%.
- **Sweep:** 3 builds × {ijk, ikj, tiled, omp} × N ∈ {128, 256, 512, 1024} × threads ∈ {1, 2, 4, 8} for omp = **420 runs**, automated by `scripts/run_bench.sh`.
- **Profiling:** hardware counters (`perf stat`) were not available on the VM, so cache behavior was measured with **cachegrind** (Valgrind's cache simulator).
- **Memory safety:** verified with Valgrind memcheck (all allocations freed, 0 errors).

## Results

### 1. Loop order is the biggest win (N=1024, single thread, median of 5)

| Build | ijk | ikj | ikj speedup |
|---|---|---|---|
| -O0 | 5.64 s | 1.99 s | 2.8× |
| -O2 | 5.81 s | 0.390 s | 14.9× |
| -O3 -march=native | ≈5.4 s (0.4 GFLOP/s) | ≈0.30 s (7.2 GFLOP/s) | ≈18× |

- **Compiler optimization doesn't help ijk at all** (≈5.4–5.8 s at every level), because it's memory-bound: the CPU spends its time waiting for data, not computing.
- **The same optimizations make ikj ~6.6× faster** (-O0 → -O3), because its contiguous inner loop lets the compiler keep values in registers and use SIMD.

### 2. Profiling confirms the cause (cachegrind, N=256, -O2)

| | ijk | ikj |
|---|---|---|
| Instructions executed | 143.5 M | 143.3 M |
| Data accesses | 54.2 M | 54.2 M |
| **L1 data misses** | **16.9 M** | **2.1 M** |
| **L1 miss rate** (reads) | **31.2%** (46.7%) | **4.0%** (5.9%) |
| Last-level misses | 26.6 K | 26.6 K |

Both versions do the **same work and the same number of memory accesses**, but ijk misses the L1 cache **~8× more often**. ijk's read miss rate of ~47% matches the model: of its two reads per step, A (row-wise) hits and B (column-wise) misses. Last-level misses are just compulsory misses (each cache line loaded once: 3 × 256² × 8 B ÷ 64 B ≈ 24.6 K).

### 3. Tiling helps once the code is compute-efficient

| Test | ikj | Best tiled | Speedup |
|---|---|---|---|
| -O2, N=1024 | 0.398 s | 0.357 s (T=256) | 1.1× (T=32/64 were *slower*) |
| -O2, N=2048 | 3.505 s | 3.004 s (T=128) | 1.17× |
| **-O3, N=1024** | ≈0.30 s | **≈0.20 s (T=64)** | **≈1.5×** |

- At -O2, small tiles cost more in loop overhead than they saved; ikj's sequential stream was already prefetcher-friendly and the data fit in the 72 MB L3.
- At -O3, SIMD makes the math fast enough that the code becomes **memory-bound**, and then reducing memory traffic pays off. **Fixing one bottleneck (compute) exposed the next (memory).**

### 4. OpenMP scaling depends on problem size

![OpenMP scaling](results/omp_scaling_O3.png)

| N (-O3) | 2 threads | 4 threads | 8 threads |
|---|---|---|---|
| 1024 | 2.2× | 4.3× | 6.8× |
| 512 | 1.8× | 3.3× | 4.8× |
| 256 | 1.6× | 2.5× | 2.4× |
| 128 | 1.1× | 1.4× | 1.1× |

- **Large problems scale well:** N=1024 reaches 6.8× on 8 threads (49 GFLOP/s), and is slightly **superlinear at 4 threads**, likely because each core's private L1/L2 holds a smaller share of the data.
- **Small problems don't:** at N=128 the whole multiply takes well under a millisecond, so thread startup and barrier synchronization cost as much as the work itself (**granularity**).
- **Oversubscription:** FLIP's load average was ~4.5 of 8 vCPUs from other users. At -O2, 8 threads were *slower* than 4 for small N (e.g. 8.2 ms vs 0.42 ms at N=128): when the OS pauses one thread for another user's process (about one scheduler time slice, a few ms), all threads wait at the barrier. This also explains the wide error bar on the 8-thread bar above.

### Summary: the whole journey (N=1024)

| Version | GFLOP/s | vs start |
|---|---|---|
| ijk (-O2) | 0.37 | 1× |
| ikj (-O2): loop order | 5.5 | 15× |
| ikj (-O3 -march=native): SIMD | 7.2 | 19× |
| tiled (-O3): cache blocking | 10.6 | 29× |
| omp, 4 threads (-O3) | 30.9 | 84× |
| omp, 8 threads (-O3) | 49.0 | ≈130× |

GFLOP/s = 2·N³ / time / 10⁹, using median times.

## Limitations

- **Shared VM:** other users' load (≈4.5 of 8 vCPUs) adds noise and limits 8-thread scaling. Results would be cleaner on a dedicated machine.
- **No hardware counters:** `perf stat` reported `<not supported>` on the VM, so cache data comes from cachegrind's simulation rather than the real CPU (no IPC measurements).
- **Fixed tile size in the sweep:** T=64 was used for all builds; the best T differs by build (128–256 at -O2).
- **Tiled version assumes N is a multiple of T.**
- **Square matrices only.**

## Next steps

- Combine tiling + OpenMP (parallelize the `ii` loop of `mm_tiled`).
- Rerun the thread sweep when the server is idle, and log `uptime` with each run.
- Measure IPC and cache misses with real hardware counters (`perf stat`, or AMD uProf on EPYC).
- Compare against an optimized BLAS library (OpenBLAS, AMD AOCL).
- Run the same study on an AMD EPYC system and compare against this Xeon, where EPYC's per-chiplet L3 layout may change the best tile size and scaling behavior.
- Handle non-square and non-multiple-of-T sizes.

## How to reproduce

Requirements: Linux, GCC with OpenMP, Python 3 with pandas and matplotlib, Valgrind (optional).

```bash
git clone git@github.com:alnnguyen/mm-bench.git
cd mm-bench

make                          # builds mm_O0, mm_O2, mm_O3
./mm_O3 ikj 1024              # run one version: <version> <N> [tile size]
./mm_O3 tiled 1024 64
OMP_NUM_THREADS=4 ./mm_O3 omp 1024

./scripts/run_bench.sh        # full 420-run sweep → results/results.csv + system_info.txt
python3 scripts/plot.py       # summary table + charts in results/

# Cache profiling (slow; use small N)
valgrind --tool=cachegrind --cache-sim=yes ./mm_O2 ijk 256
```

Output format: `version,n,threads,seconds,checksum`.

## Project structure

```
mm-bench/
├── src/mm.c               # ijk, ikj, tiled, omp + timing and checksum
├── Makefile               # -O0 / -O2 / -O3 -march=native builds
├── scripts/run_bench.sh   # automated, repeated benchmark sweep
├── scripts/plot.py        # pandas summary (median/std) + matplotlib charts
└── results/               # results.csv, system_info.txt, cachegrind output, charts
```

## What I learned

- **Memory access patterns often matter more than the amount of math.** Same instructions, same accesses, 8× more cache misses, 15× slower.
- **Optimizations interact.** Compiler SIMD can't help memory-bound code, and tiling only paid off once SIMD made the code memory-bound.
- **Measure, don't assume.** My first tiling attempt was slower; the best tile size and thread count depended on the hardware and the machine's load.
- **Reproducibility takes discipline:** fixed inputs, checksums, repeated runs, medians, and recording the system configuration with every result.