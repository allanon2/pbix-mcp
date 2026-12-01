# Special-weight position bytes: GetSortKey("a" * n + "-") for n around byte boundaries (x3, C-S3).
$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ci = [Globalization.CultureInfo]::InvariantCulture.CompareInfo
$o = New-Object Collections.Generic.List[string]
$ns = @(1, 2, 250, 251, 252, 253, 254, 255, 256, 257, 258, 259, 260, 300, 509, 510, 511, 512, 513, 514, 515, 65278, 65279, 65280, 65281, 65282, 65283, 65284, 65532, 65533, 65534, 65535, 65536, 65537, 65792, 65793, 65794, 131069, 131070, 131071, 131072, 131073)
foreach ($n in $ns) {
  $k = $ci.GetSortKey(('a' * $n) + '-').KeyData
  $sb = New-Object Text.StringBuilder
  for ($i = [Math]::Max(0, $k.Length - 8); $i -lt $k.Length; $i++) { [void]$sb.Append($k[$i].ToString('x2')) }
  $o.Add([string]$n + "`t" + $sb.ToString())
}
[IO.File]::WriteAllLines((Join-Path $dir 'keys.tsv'), $o)
