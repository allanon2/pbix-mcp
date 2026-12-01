# x3 follow-up: decimal.Parse/TryParse past 29 digits, (decimal)double of whole doubles, DateTimeOffset offsets.
$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$inv = [Globalization.CultureInfo]::InvariantCulture
$sty = [Globalization.NumberStyles]::Float
$o = New-Object Collections.Generic.List[string]
foreach ($s in [IO.File]::ReadAllLines((Join-Path $dir 'parse_cases.txt'))) {
  if ($s.Length -eq 0) { continue }
  $r = [decimal]0
  $ok = [decimal]::TryParse($s, $sty, $inv, [ref]$r)
  if ($ok) { $o.Add('P' + "`t" + $s + "`t" + $r.ToString('G', $inv)) } else { $o.Add('P' + "`t" + $s + "`tFAIL") }
}
foreach ($d in [double[]]@(1e15, 1.2345678901234567e17, 9.2233720368547758e18, 9.2233720368547777e18, 1e19, 1.2345678901234567e28, 7.9228162514264e28, 7.92281625142643e28, 7.922816251426434e28, 1e29, -1.2345678901234567e28, 1.2345678901234565e20, 2.5e16, 9007199254740993)) {
  try { $o.Add('D' + "`t" + $d.ToString('R', $inv) + "`t" + ([decimal]$d).ToString('G', $inv)) }
  catch { $o.Add('D' + "`t" + $d.ToString('R', $inv) + "`tERR " + $_.Exception.GetType().Name) }
}
foreach ($m in @(840, 841, -840, -841, 90, -90)) {
  try { $x = New-Object DateTimeOffset 2020, 1, 1, 0, 0, 0, ([TimeSpan]::FromMinutes($m)); $o.Add('O' + "`t" + $m + "`t" + $x.ToString('o', $inv)) }
  catch { $e = $_.Exception; while ($e.InnerException) { $e = $e.InnerException }; $o.Add('O' + "`t" + $m + "`tERR " + $e.GetType().Name + ': ' + $e.Message.Split("`n")[0]) }
}
[IO.File]::WriteAllLines((Join-Path $dir 'measure2.tsv'), $o)
