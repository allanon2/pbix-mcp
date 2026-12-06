#!/bin/bash
# Run the zone differential's cases on the NUC and fetch results. Usage: nuc_run.sh CASES.tsv RESULTS.tsv
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
opts=(-o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20 -i "$HOME/.ssh/id_ed25519_fleet")
host="nuc@100.66.4.127"
lim() { perl -e 'alarm shift; exec @ARGV or die "exec $ARGV[0]: $!\n"' "$@"; }
rdir='C:\Users\NUC\pivot-studio\probe\zones'
rdir_scp='C:/Users/NUC/pivot-studio/probe/zones'
cp "$1" "$here/.cases.upload.tsv"
echo "step upload"; lim 120 scp "${opts[@]}" "$here/run.ps1" "$host:$rdir_scp/"
lim 120 scp "${opts[@]}" "$here/.cases.upload.tsv" "$host:$rdir_scp/cases.tsv"
rm -f "$here/.cases.upload.tsv"
echo "step run"; lim 900 ssh "${opts[@]}" "$host" "powershell -NoProfile -ExecutionPolicy Bypass -File $rdir\\run.ps1"
echo "step fetch"; lim 120 scp "${opts[@]}" "$host:$rdir_scp/results.tsv" "$2"
echo "VERDICT ok: $(wc -l < "$2") lines in $2"
