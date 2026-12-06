# Every Windows time zone as .NET Framework builds it from the registry (pivot-studio #380): its base offset and its
# adjustment rules exactly as TimeZoneInfo holds them (GetAdjustmentRules, and the internal BaseUtcOffsetDelta by
# reflection). TSV, ticks throughout. Writes zones.tsv beside this script.
$ErrorActionPreference = 'Stop'
$out = Join-Path $PSScriptRoot 'zones.tsv'
$flags = [Reflection.BindingFlags]'NonPublic,Instance'
$lines = New-Object System.Collections.Generic.List[string]
$lines.Add("V`t" + [Environment]::Version.ToString() + "`t" + [Environment]::OSVersion.Version.ToString())
foreach ($z in [TimeZoneInfo]::GetSystemTimeZones()) {
    $lines.Add("Z`t" + $z.Id + "`t" + $z.BaseUtcOffset.Ticks + "`t" + $z.SupportsDaylightSavingTime)
    foreach ($r in $z.GetAdjustmentRules()) {
        $delta = $r.GetType().GetProperty('BaseUtcOffsetDelta', $flags).GetValue($r, $null)
        $f = @("R", $z.Id, $r.DateStart.Ticks, $r.DateEnd.Ticks, $r.DaylightDelta.Ticks, $delta.Ticks)
        foreach ($t in @($r.DaylightTransitionStart, $r.DaylightTransitionEnd)) {
            $f += @([int]$t.IsFixedDateRule, $t.Month, $t.Week, $t.Day, [int]$t.DayOfWeek, $t.TimeOfDay.Ticks)
        }
        $lines.Add($f -join "`t")
    }
}
[IO.File]::WriteAllLines($out, $lines)
Write-Output ("zones " + ($lines | Where-Object { $_.StartsWith("Z`t") }).Count + ", rules " + ($lines | Where-Object { $_.StartsWith("R`t") }).Count)
