#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
sh "$here/run.sh"
sh "$here/run_nusmv.sh"
