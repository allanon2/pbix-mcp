# zone differential (#380): each case's offset in ticks from .NET Framework's TimeZoneInfo, or ERR:<exception type>
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$zones = @{}
foreach ($z in [TimeZoneInfo]::GetSystemTimeZones()) { $zones[$z.Id] = $z }
$sb = New-Object System.Text.StringBuilder
foreach ($line in [IO.File]::ReadAllLines((Join-Path $here 'cases.tsv'))) {
    if ($line.Length -eq 0) { continue }
    $f = $line.Split("`t")
    $z = $zones[$f[0]]
    try {
        if ($f[1] -eq 'W') { $d = New-Object DateTime ([long]$f[2]), ([DateTimeKind]::Unspecified) }
        else { $d = New-Object DateTime ([long]$f[2]), ([DateTimeKind]::Utc) }
        $r = $z.GetUtcOffset($d).Ticks
    } catch { $r = 'ERR:' + $_.Exception.GetBaseException().GetType().Name }
    [void]$sb.Append($line).Append("`t").Append($r).Append("`n")
}
[IO.File]::WriteAllText((Join-Path $here 'results.tsv'), $sb.ToString())
Write-Output 'done'
