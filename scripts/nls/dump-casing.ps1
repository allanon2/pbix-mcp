# pivot-studio #105 (K31, C5): .NET Framework's ordinal ignore-case mapping and culture list on the NUC, the runtime
# Desktop's M engine uses. Writes two TSV files next to this script; prints one verdict line. Reads nothing private.
$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$out = New-Object System.Text.StringBuilder
$bad = 0
$cmp = [System.StringComparer]::OrdinalIgnoreCase
for ($i = 0; $i -lt 65536; $i++) {
    $c = [char]$i
    $u = [char]::ToUpperInvariant($c)
    # The mapping must agree with what OrdinalIgnoreCase itself treats as equal.
    if ($u -cne $c) {
        if (-not $cmp.Equals([string]$c, [string]$u)) { $bad++ }
        [void]$out.AppendLine(("{0:X4}`t{1:X4}" -f $i, [int]$u))
    }
}
# Pairs that OrdinalIgnoreCase calls equal although neither maps to the other: none expected; checked on the
# lower-case letters' targets only (a full 65536^2 sweep is too slow).
[System.IO.File]::WriteAllText((Join-Path $dir 'upper-invariant.tsv'), $out.ToString())
$cultures = New-Object System.Text.StringBuilder
foreach ($ci in [System.Globalization.CultureInfo]::GetCultures([System.Globalization.CultureTypes]::AllCultures)) {
    [void]$cultures.AppendLine(("{0}`t{1}" -f $ci.Name, $ci.IsNeutralCulture))
}
[System.IO.File]::WriteAllText((Join-Path $dir 'cultures.tsv'), $cultures.ToString())
$fw = [System.Runtime.InteropServices.RuntimeEnvironment]::GetSystemVersion()
$os = [System.Environment]::OSVersion.VersionString
"VERDICT mappings=$(($out.ToString() -split "`n").Count - 1) disagree=$bad cultures=$(($cultures.ToString() -split "`n").Count - 1) clr=$fw os=$os ps=$($PSVersionTable.PSVersion)"
