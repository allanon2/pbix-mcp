# Evaluate gen_cases.py's cases on .NET Framework (Windows PowerShell 5.1) for the culture IndexOf / Compare
# differential (pivot-studio #105, audit K32). Reads cases.tsv next to this script, writes results.tsv:
#   id <TAB> result                      (kind I: CompareInfo.IndexOf)
#   id <TAB> sign <TAB> keyA <TAB> keyB  (kind C: CompareInfo.Compare and both GetSortKey key bytes)
# Lines starting with # are the header. Streams both files; holds one case at a time.
$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$inPath = Join-Path $dir 'cases.tsv'
$outPath = Join-Path $dir 'results.tsv'
$tab = "`t"
$w = New-Object IO.StreamWriter($outPath, $false, (New-Object Text.UTF8Encoding $false))
$w.WriteLine('# clr ' + [Environment]::Version + ' ps ' + $PSVersionTable.PSVersion + ' os ' + [Environment]::OSVersion.VersionString)
$w.WriteLine('# framework ' + [Runtime.InteropServices.RuntimeEnvironment]::GetSystemVersion() + ' ' + [Runtime.InteropServices.RuntimeInformation]::FrameworkDescription)

function Decode([string]$h) {
    if ($h -ceq '-') { return '' }
    $parts = $h.Split(' ')
    $chars = New-Object char[] $parts.Length
    for ($i = 0; $i -lt $parts.Length; $i++) { $chars[$i] = [char][Convert]::ToInt32($parts[$i], 16) }
    return New-Object string (,$chars)
}

function KeyHex($k) {
    $b = $k.KeyData
    $sb = New-Object Text.StringBuilder
    foreach ($x in $b) { [void]$sb.Append($x.ToString('x2')) }
    return $sb.ToString()
}

$n = 0
foreach ($line in [IO.File]::ReadLines($inPath)) {
    if ($line.Length -eq 0) { continue }
    $f = $line.Split($tab)
    $id = $f[0]; $kind = $f[1]; $cul = $f[3]; $opt = $f[4]
    if ($cul -ceq '-') { $cul = '' }
    $o = [Globalization.CompareOptions]::None
    if ($opt -ceq 'IgnoreCase') { $o = [Globalization.CompareOptions]::IgnoreCase }
    $s = Decode $f[5]
    $v = Decode $f[6]
    $ci = [Globalization.CultureInfo]::GetCultureInfo($cul).CompareInfo
    try {
        if ($kind -ceq 'I') {
            $r = $ci.IndexOf($s, $v, $o)
            $w.WriteLine($id + $tab + $r)
        } else {
            $r = [Math]::Sign($ci.Compare($s, $v, $o))
            $w.WriteLine($id + $tab + $r + $tab + (KeyHex $ci.GetSortKey($s, $o)) + $tab + (KeyHex $ci.GetSortKey($v, $o)))
        }
    } catch {
        $w.WriteLine($id + $tab + 'ERR ' + $_.Exception.GetType().Name)
    }
    $n++
}
$w.WriteLine('# done ' + $n)
$w.Close()
