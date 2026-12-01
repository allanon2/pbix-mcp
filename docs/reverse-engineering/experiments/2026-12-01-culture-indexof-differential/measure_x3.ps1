# x3 measurements (pivot-studio #105, review 2026-12-01): .NET decimal sums past 28 digits, and time-zone
# conversion at the calendar's edges. Writes measure.tsv next to this script: label <TAB> result.
$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$out = New-Object IO.StreamWriter((Join-Path $dir 'measure.tsv'), $false, (New-Object Text.UTF8Encoding $false))
$inv = [Globalization.CultureInfo]::InvariantCulture
$tab = "`t"
$out.WriteLine('# clr ' + [Environment]::Version + ' ' + [Runtime.InteropServices.RuntimeInformation]::FrameworkDescription)
function Rec($label, [scriptblock]$sb) {
    try { $r = & $sb; $out.WriteLine($label + $tab + $r) }
    catch { $e = $_.Exception; while ($e.InnerException) { $e = $e.InnerException }; $out.WriteLine($label + $tab + 'ERR ' + $e.GetType().Name + ': ' + $e.Message) }
}
function D([string]$s) { return [decimal]::Parse($s, [Globalization.NumberStyles]::Float, $inv) }
$sums = @(
  @('1000000000000000000000000000', '0.1'), @('10000000000000000000000000000', '1'),
  @('0', '79228162514264337593543950335'), @('79228162514264337593543950335', '0.4'),
  @('79228162514264337593543950335', '0.5'), @('79228162514264337593543950334', '0.5'),
  @('79228162514264337593543950335', '1'), @('-79228162514264337593543950335', '-1'),
  @('10000000000000000000000000000', '0.5'), @('10000000000000000000000000001', '0.5'),
  @('10000000000000000000000000000', '1.5'), @('10000000000000000000000000000', '2.5'),
  @('10000000000000000000000000000', '0.51'), @('10000000000000000000000000000', '0.05'),
  @('1000000000000000000000000000', '0.05'), @('1000000000000000000000000000', '0.15'),
  @('1000000000000000000000000000', '0.25'), @('1000000000000000000000000000', '0.0'),
  @('1.0000000000000000000000000001', '1'), @('1.0000000000000000000000000005', '1'),
  @('1.0000000000000000000000000015', '1'), @('1.0000000000000000000000000025', '1'),
  @('-1000000000000000000000000000', '-0.25'), @('0.1000000000000000000000000000', '0.2'),
  @('12345678901234567890123456789', '0.5'), @('12345678901234567890123456788', '0.5')
)
foreach ($p in $sums) { Rec ('sum ' + $p[0] + ' + ' + $p[1]) { ((D $p[0]) + (D $p[1])).ToString('G', $inv) } }
foreach ($s in @(('1.' + ('0' * 29)), ('1.' + ('0' * 28) + '1'), ('0.' + ('9' * 29)), ('0.' + ('9' * 28)))) {
  Rec ('parse ' + $s) { (D $s).ToString('G', $inv) }
}
$p10 = [TimeZoneInfo]::CreateCustomTimeZone('p10', [TimeSpan]::FromHours(10), 'p10', 'p10')
$m10 = [TimeZoneInfo]::CreateCustomTimeZone('m10', [TimeSpan]::FromHours(-10), 'm10', 'm10')
$utc = [DateTimeKind]::Utc
Rec 'tz max+10' { [TimeZoneInfo]::ConvertTimeFromUtc((New-Object DateTime 9999, 12, 31, 23, 0, 0, $utc), $p10).ToString('o', $inv) }
Rec 'tz min-10' { [TimeZoneInfo]::ConvertTimeFromUtc((New-Object DateTime 1, 1, 1, 1, 0, 0, $utc), $m10).ToString('o', $inv) }
Rec 'tz local max' { [TimeZoneInfo]::ConvertTimeFromUtc((New-Object DateTime 9999, 12, 31, 23, 0, 0, $utc), [TimeZoneInfo]::Local).ToString('o', $inv) }
Rec 'tz local id' { [TimeZoneInfo]::Local.Id }
Rec 'dto 1-1-1 +14' { (New-Object DateTimeOffset 1, 1, 1, 0, 0, 0, ([TimeSpan]::FromHours(14))).ToString('o', $inv) }
Rec 'dto 9999-12-31T23 -5' { (New-Object DateTimeOffset 9999, 12, 31, 23, 0, 0, ([TimeSpan]::FromHours(-5))).ToString('o', $inv) }
Rec 'dto 1-1-1T14 +14' { (New-Object DateTimeOffset 1, 1, 1, 14, 0, 0, ([TimeSpan]::FromHours(14))).ToString('o', $inv) }
$out.WriteLine('# done')
$out.Close()
