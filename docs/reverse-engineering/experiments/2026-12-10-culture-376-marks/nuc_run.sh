#!/bin/bash
# Run the differential's cases on the NUC (.NET Framework) and fetch the results.
# Usage: nuc_run.sh CASES.tsv RESULTS.tsv   (each remote step has a hard time limit; set -e stops at the first failure)
# Run it under fleet-job (its log and silence watch), one run at a time: the remote folder is fixed.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
cases="$1"; results="$2"
key="$HOME/.ssh/id_ed25519_fleet"
host="nuc@100.66.4.127"
opts=(-o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20 -i "$key")
lim() { perl -e 'alarm shift; exec @ARGV or die "exec $ARGV[0]: $!\n"' "$@"; }
rdir='C:\Users\NUC\pivot-studio\measure\r376'
rdir_scp='C:/Users/NUC/pivot-studio/measure/r376'
echo "step mkdir"
lim 60 ssh "${opts[@]}" "$host" "powershell -NoProfile -Command New-Item -ItemType Directory -Force -Path $rdir"
echo "step upload"
lim 120 scp "${opts[@]}" "$here/run.ps1" "$cases" "$host:$rdir_scp/"
if [ "$(basename "$cases")" != "cases.tsv" ]; then
  lim 60 ssh "${opts[@]}" "$host" "powershell -NoProfile -Command Move-Item -Force $rdir\\$(basename "$cases") $rdir\\cases.tsv"
fi
echo "step run"
lim 2400 ssh "${opts[@]}" "$host" "powershell -NoProfile -ExecutionPolicy Bypass -File $rdir\\run.ps1"
echo "step fetch"
lim 120 scp "${opts[@]}" "$host:$rdir_scp/results.tsv" "$results"
echo "VERDICT ok: $(wc -l < "$results") lines in $results"
