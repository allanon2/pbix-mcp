#!/bin/bash
# Run one of this experiment's PowerShell scripts on the NUC (.NET Framework 4.8, as the M engine's container) and
# fetch what it wrote. Usage: nuc_run.sh SCRIPT.ps1 OUTPUT_NAME LOCAL_OUT [CASES.tsv [EXTRA ...]]
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
opts=(-o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20 -i "$HOME/.ssh/id_ed25519_fleet")
host="nuc@100.66.4.127"
lim() { perl -e 'alarm shift; exec @ARGV or die "exec $ARGV[0]: $!\n"' "$@"; }
rdir='C:\Users\NUC\pivot-studio\measure\dax-cultures-405'
rdir_scp='C:/Users/NUC/pivot-studio/measure/dax-cultures-405'
script="$1"; out="$2"; local_out="$3"
echo "step mkdir"; lim 60 ssh "${opts[@]}" "$host" "powershell -NoProfile -Command New-Item -ItemType Directory -Force -Path $rdir" >/dev/null
echo "step upload"; lim 120 scp "${opts[@]}" "$here/$script" "$host:$rdir_scp/"
if [ "$#" -ge 4 ]; then lim 300 scp "${opts[@]}" "$4" "$host:$rdir_scp/cases.tsv"; fi
for extra in "${@:5}"; do lim 120 scp "${opts[@]}" "$extra" "$host:$rdir_scp/"; done   # uploaded under their names
echo "step run"; lim 1200 ssh "${opts[@]}" "$host" "powershell -NoProfile -ExecutionPolicy Bypass -File $rdir\\$script"
echo "step fetch"; lim 300 scp "${opts[@]}" "$host:$rdir_scp/$out" "$local_out"
echo "VERDICT ok: $(wc -l < "$local_out") lines in $local_out"
