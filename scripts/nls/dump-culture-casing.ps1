# pivot-studio #105 (audit HL47-HL48): TextInfo.ToUpper(string) per culture on the NUC, the runtime Desktop's M
# engine runs Text.Upper with. For each culture, every UTF-16 unit as a one-unit string (lone surrogates included)
# and every code point of plane 1 as its surrogate pair; writes upper-<culture>.tsv (input units, output units, in
# hex, only where they differ) next to this script; prints one verdict line. Reads nothing private.
$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
function Hex([string]$s) { ($s.ToCharArray() | ForEach-Object { '{0:X4}' -f [int]$_ }) -join ' ' }
$summary = @()
foreach ($name in @('en-US', 'en-AU', '', 'tr-TR', 'az', 'de-DE')) {
    $ti = [System.Globalization.CultureInfo]::GetCultureInfo($name).TextInfo
    $out = New-Object System.Text.StringBuilder
    $n = 0; $lengthChanged = 0
    for ($i = 0; $i -lt 65536; $i++) {
        $s = [string][char]$i
        $u = $ti.ToUpper($s)
        if (-not [string]::Equals($u, $s, [System.StringComparison]::Ordinal)) {
            if ($u.Length -ne 1) { $lengthChanged++ }
            [void]$out.AppendLine(("{0}`t{1}" -f (Hex $s), (Hex $u))); $n++
        }
    }
    for ($cp = 0x10000; $cp -le 0x1FFFF; $cp++) {   # plane 1: Unicode has no cased letter past it
        $s = [char]::ConvertFromUtf32($cp)
        $u = $ti.ToUpper($s)
        if (-not [string]::Equals($u, $s, [System.StringComparison]::Ordinal)) {
            if ($u.Length -ne 2) { $lengthChanged++ }
            [void]$out.AppendLine(("{0}`t{1}" -f (Hex $s), (Hex $u))); $n++
        }
    }
    $file = if ($name -eq '') { 'upper-culture-invariant.tsv' } else { "upper-culture-$name.tsv" }
    [System.IO.File]::WriteAllText((Join-Path $dir $file), $out.ToString())
    $summary += "$(if ($name -eq '') { 'invariant' } else { $name })=$n/len$lengthChanged"
}
$fw = [System.Runtime.InteropServices.RuntimeEnvironment]::GetSystemVersion()
$os = [System.Environment]::OSVersion.VersionString
"VERDICT $($summary -join ' ') clr=$fw os=$os ps=$($PSVersionTable.PSVersion)"
