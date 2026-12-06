#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
command -v spin >/dev/null 2>&1 || { echo "spin is required (Spin 6.x)" >&2; exit 127; }
command -v gcc >/dev/null 2>&1 || { echo "gcc is required" >&2; exit 127; }
mkdir -p "$here/results"
build=$(mktemp -d)
trap 'rm -rf "$build"' EXIT HUP INT TERM
cp "$here/request_response.pml" "$build/"

for property in p1 p2 p3 p4 p6; do
    (cd "$build" && spin -search -ltl "$property" request_response.pml) >"$here/results/${property}.log" 2>&1
done

# P5 is intentionally false: P09 allows s1 to loop forever.
(cd "$build" && spin -search -ltl p5 request_response.pml) >"$here/results/p5.log" 2>&1 || true
grep -Eq 'errors: [1-9][0-9]*' "$here/results/p5.log" || {
    echo "expected a counterexample for P5" >&2
    exit 1
}
(cd "$build" && spin -t -p -g request_response.pml) >"$here/results/p5_counterexample.txt" 2>&1 || true
cp "$build/request_response.pml.trail" "$here/results/p5.trail"
