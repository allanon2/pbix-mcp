# pivot-studio #105 (K32, K31): Windows' NLS sort keys for every UTF-16 unit, as .NET Framework 4's CompareInfo
# (the runtime Desktop's M engine uses) gives them, and OrdinalIgnoreCase's equality classes. Writes TSV files next
# to this script; prints one verdict line. Shared machine: no GUI, no Desktop, small memory.
$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$opts = @{ 'None' = [System.Globalization.CompareOptions]::None; 'IgnoreCase' = [System.Globalization.CompareOptions]::IgnoreCase }
$lines = 0
foreach ($name in @('', 'en-US', 'en-AU')) {
    $ci = [System.Globalization.CultureInfo]::GetCultureInfo($name).CompareInfo
    foreach ($o in @('None', 'IgnoreCase')) {
        $sb = New-Object System.Text.StringBuilder
        for ($i = 0; $i -lt 65536; $i++) {
            $k = $ci.GetSortKey([string][char]$i, $opts[$o]).KeyData
            [void]$sb.AppendLine(("{0:X4}`t{1}" -f $i, [System.BitConverter]::ToString($k).Replace('-', '')))
            $lines++
        }
        $file = "sortkey-" + $(if ($name -eq '') { 'invariant' } else { $name }) + "-$o.tsv"
        [System.IO.File]::WriteAllText((Join-Path $dir $file), $sb.ToString())
    }
}
# OrdinalIgnoreCase's classes: bucket every unit by its hash, then split each bucket by the comparer's own equality.
$cmp = [System.StringComparer]::OrdinalIgnoreCase
$buckets = @{}
for ($i = 0; $i -lt 65536; $i++) {
    $s = [string][char]$i
    $h = $cmp.GetHashCode($s)
    if (-not $buckets.ContainsKey($h)) { $buckets[$h] = New-Object System.Collections.ArrayList }
    [void]$buckets[$h].Add($i)
}
$eq = New-Object System.Text.StringBuilder
$classes = 0
foreach ($b in $buckets.Values) {
    if ($b.Count -lt 2) { continue }
    $done = @{}
    foreach ($x in $b) {
        if ($done.ContainsKey($x)) { continue }
        $cls = @($x)
        foreach ($y in $b) {
            if ($y -ne $x -and -not $done.ContainsKey($y) -and $cmp.Equals([string][char]$x, [string][char]$y)) { $cls += $y; $done[$y] = 1 }
        }
        $done[$x] = 1
        if ($cls.Count -gt 1) { [void]$eq.AppendLine((($cls | ForEach-Object { '{0:X4}' -f $_ }) -join "`t")); $classes++ }
    }
}
[System.IO.File]::WriteAllText((Join-Path $dir 'ordinal-ignorecase-classes.tsv'), $eq.ToString())
"VERDICT sortkey_lines=$lines ignorecase_classes=$classes clr=$([System.Runtime.InteropServices.RuntimeEnvironment]::GetSystemVersion()) os=$([System.Environment]::OSVersion.VersionString)"
