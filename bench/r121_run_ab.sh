#!/usr/bin/env bash
# R121 (#20): run bench/r121_suppress_ab.py in alternating processes, A (base) then B (this checkout).
# usage: bench/r121_run_ab.sh A_ROOT B_ROOT PAIRS PYTHON NATIVE_DIR OUT
A=$1; B=$2; N=$3; PY=$4; NAT=$5; OUT=$6
: > "$OUT"
for i in $(seq 1 "$N"); do
  for side in A B; do
    root=$A; [ "$side" = B ] && root=$B
    line=$(PYTHONPATH="$NAT" "$PY" "$(dirname "$0")/r121_suppress_ab.py" "$root" 2>/dev/null | grep '^R121JSON ')
    echo "$i $side $(cut -d' ' -f1 /proc/loadavg) ${line#R121JSON }" >> "$OUT"
  done
done
