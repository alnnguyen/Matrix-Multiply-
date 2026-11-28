import pandas as pd
import matplotlib
matplotlib.use("Agg")          # draw to files, not a window (FLIP has no display)
import matplotlib.pyplot as plt

# Load the CSV into a DataFrame (a table)
df = pd.read_csv("results/results.csv")

print(df.head())          # first 5 rows, to check it loaded right
print(len(df), "rows")    # should be 420

# Group identical setups together and summarize their 5 runs
summary = (
    df.groupby(["build", "version", "n", "threads"])["seconds"]
      .agg(["median", "std", "min", "max"])
      .reset_index()
)

# Add GFLOP/s: 2 * N^3 operations / time / 1e9
summary["gflops"] = 2 * summary["n"] ** 3 / summary["median"] / 1e9

print(summary.to_string(index=False))

# ---------- Chart 1: version comparison at N=1024, -O3 ----------
N = 1024
sel = summary[(summary["build"] == "mm_O3") & (summary["n"] == N)].copy()

# One bar per version; for omp, show 4 and 8 threads separately
sel = sel[(sel["version"] != "omp") | (sel["threads"].isin([4, 8]))]
sel["label"] = sel.apply(
    lambda r: f"omp ({r['threads']}T)" if r["version"] == "omp" else r["version"], axis=1
)
order = ["ijk", "ikj", "tiled", "omp (4T)", "omp (8T)"]
sel = sel.set_index("label").loc[order].reset_index()

# Error bars: GFLOP/s at the slowest and fastest of the 5 runs
flops = 2 * N ** 3 / 1e9
err_low = sel["gflops"] - flops / sel["max"]
err_high = flops / sel["min"] - sel["gflops"]

plt.figure(figsize=(8, 5))
plt.bar(sel["label"], sel["gflops"], yerr=[err_low, err_high], capsize=5)
plt.ylabel("GFLOP/s (higher is better)")
plt.title(f"Matrix multiply, N={N}, -O3 -march=native (median of 5 runs)")
for x, y in zip(sel["label"], sel["gflops"]):
    plt.text(x, y, f"{y:.1f}", ha="center", va="bottom")
plt.tight_layout()
plt.savefig("results/versions_n1024_O3.png", dpi=150)
plt.close()

# ---------- Chart 2: OpenMP thread scaling, -O3 ----------
omp = summary[(summary["build"] == "mm_O3") & (summary["version"] == "omp")]

plt.figure(figsize=(7, 5))
for n, grp in omp.groupby("n"):
    grp = grp.sort_values("threads")
    base = grp[grp["threads"] == 1]["median"].iloc[0]       # 1-thread time
    speedup = base / grp["median"]
    plt.plot(grp["threads"], speedup, marker="o", label=f"N={n}")

threads = [1, 2, 4, 8]
plt.plot(threads, threads, "k--", label="Perfect scaling")  # ideal line y = x
plt.xlabel("Threads")
plt.ylabel("Speedup vs 1 thread")
plt.xticks(threads)
plt.title("OpenMP scaling, -O3 (FLIP: 8 vCPUs, shared, load ~4.5)")
plt.legend()
plt.grid(alpha=0.3)
plt.tight_layout()
plt.savefig("results/omp_scaling_O3.png", dpi=150)
plt.close()

print("Saved results/versions_n1024_O3.png and results/omp_scaling_O3.png")