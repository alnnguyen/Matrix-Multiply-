#!/bin/bash
set -euo pipefail

# Always run from the project root (mm-bench), wherever the script is called from
cd "$(dirname "$0")/.."

# Rebuild everything fresh so we never benchmark an old binary
make clean
make

mkdir -p results
OUTPUT="results/results.csv"
SYSINFO="results/system_info.txt"
RUNS=5
TILE_SIZE=64

# Record the system setup, for reproducibility
{
    echo "Date: $(date)"
    echo "Host: $(hostname)"
    echo
    echo "== Compiler =="
    gcc --version | head -1
    echo
    echo "== CPU =="
    lscpu
} > "$SYSINFO"

# CSV header (overwrites any old results)
echo "build,version,n,run,threads,seconds,checksum" > "$OUTPUT"

for executable in mm_O0 mm_O2 mm_O3; do
    for version in ijk ikj tiled omp; do
        # Only omp is multithreaded; everything else runs with 1 thread
        if [[ "$version" == omp ]]; then
            thread_list="1 2 4 8"
        else
            thread_list="1"
        fi

        for t in $thread_list; do
            for size in 128 256 512 1024; do
                for run in $(seq 1 "$RUNS"); do
                    if [[ "$version" == tiled ]]; then
                        line=$(OMP_NUM_THREADS=$t "./$executable" "$version" "$size" "$TILE_SIZE")
                    else
                        line=$(OMP_NUM_THREADS=$t "./$executable" "$version" "$size")
                    fi
                    IFS=, read -r v n threads seconds checksum <<< "$line"
                    echo "$executable,$v,$n,$run,$threads,$seconds,$checksum" | tee -a "$OUTPUT"
                done
            done
        done
    done
done

echo "Done: $(($(wc -l < "$OUTPUT") - 1)) runs saved to $OUTPUT"
echo "System info saved to $SYSINFO"