#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
if [ -n "${NUSMV_BIN:-}" ]; then
    smv=$NUSMV_BIN
elif command -v NuSMV >/dev/null 2>&1; then
    smv=NuSMV
elif command -v nuXmv.sh >/dev/null 2>&1; then
    smv=nuXmv.sh
elif command -v nuXmv >/dev/null 2>&1; then
    smv=nuXmv
else
    echo "NuSMV/nuXmv is required; set NUSMV_BIN to its executable or wrapper" >&2
    exit 127
fi
mkdir -p "$here/results"
build=$(mktemp -d)
trap 'rm -rf "$build"' EXIT HUP INT TERM
printf 'read_model -i "%s"\ngo\ncheck_ctlspec\ncheck_ltlspec\nprint_reachable_states\nprint_usage\nquit\n' "$here/request_response.smv" >"$build/check.cmd"
/usr/bin/time -p "$smv" -int -source "$build/check.cmd" >"$here/results/nusmv.log" 2>&1
