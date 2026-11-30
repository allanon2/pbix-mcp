#!/bin/bash
# Run altnames.ps1 on the NUC (which alternate sort names CultureInfo's constructor accepts) and fetch altnames.tsv.
# Usage: ./nuc_altnames.sh OUT.tsv
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
opts=(-o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20 -i "$HOME/.ssh/id_ed25519_fleet")
host="nuc@100.66.4.127"
lim() { perl -e 'alarm shift; exec @ARGV or die "exec $ARGV[0]: $!\n"' "$@"; }
rdir='C:\Users\NUC\pivot-studio\probe\indexof'; rdir_scp='C:/Users/NUC/pivot-studio/probe/indexof'
lim 60 ssh "${opts[@]}" "$host" "powershell -NoProfile -Command New-Item -ItemType Directory -Force -Path $rdir" > /dev/null
lim 120 scp "${opts[@]}" "$here/altnames.ps1" "$host:$rdir_scp/"
lim 120 ssh "${opts[@]}" "$host" "powershell -NoProfile -ExecutionPolicy Bypass -File $rdir\\altnames.ps1"
lim 120 scp "${opts[@]}" "$host:$rdir_scp/altnames.tsv" "$1"
echo "VERDICT ok: $(wc -l < "$1") names in $1"
