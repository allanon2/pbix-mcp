#!/bin/bash
# Dump the NUC's zones (dump-zones.ps1) and Windows' IANA mapping, and fetch both. Each remote step has a hard limit.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
opts=(-o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20 -i "$HOME/.ssh/id_ed25519_fleet")
host="nuc@100.66.4.127"
lim() { perl -e 'alarm shift; exec @ARGV or die "exec $ARGV[0]: $!\n"' "$@"; }
rdir='C:\Users\NUC\pivot-studio\probe\zones'
rdir_scp='C:/Users/NUC/pivot-studio/probe/zones'
echo "step mkdir"; lim 60 ssh "${opts[@]}" "$host" "powershell -NoProfile -Command New-Item -ItemType Directory -Force -Path $rdir"
echo "step upload"; lim 120 scp "${opts[@]}" "$here/dump-zones.ps1" "$host:$rdir_scp/"
echo "step run"; lim 300 ssh "${opts[@]}" "$host" "powershell -NoProfile -ExecutionPolicy Bypass -File $rdir\\dump-zones.ps1"
echo "step fetch"; lim 120 scp "${opts[@]}" "$host:$rdir_scp/zones.tsv" "$here/zones.tsv"
lim 120 scp "${opts[@]}" "$host:/C:/Windows/Globalization/Time Zone/timezoneMapping.xml" "$here/timezoneMapping.xml"
echo "VERDICT ok: $(grep -c '^Z' "$here/zones.tsv") zones, $(grep -c '^R' "$here/zones.tsv") rules, $(grep -c '<MapTZ' "$here/timezoneMapping.xml") MapTZ"
