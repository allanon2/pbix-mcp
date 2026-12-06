# #388: the NumberFormatInfo of each culture the fork holds, as the M engine makes it
# (CultureService.CreateCultureInfo: new CultureInfo(name, useUserOverride: false)). One line per culture and
# property: culture<TAB>property<TAB>value, strings as \uXXXX escapes, int arrays comma-joined.
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
function esc([string]$s) { ($s.ToCharArray() | ForEach-Object { '\u{0:X4}' -f [int]$_ }) -join '' }
$props = 'NegativeSign','PositiveSign','NumberDecimalSeparator','NumberGroupSeparator','NumberGroupSizes',
    'NumberDecimalDigits','NumberNegativePattern','CurrencySymbol','CurrencyDecimalSeparator',
    'CurrencyGroupSeparator','CurrencyGroupSizes','CurrencyDecimalDigits','CurrencyPositivePattern',
    'CurrencyNegativePattern','PercentSymbol','PerMilleSymbol','PercentDecimalSeparator','PercentGroupSeparator',
    'PercentGroupSizes','PercentDecimalDigits','PercentPositivePattern','PercentNegativePattern','NaNSymbol',
    'PositiveInfinitySymbol','NegativeInfinitySymbol'
$sb = New-Object System.Text.StringBuilder
foreach ($name in @('', 'en-US', 'en-AU', 'en')) {
    try {
        $c = New-Object Globalization.CultureInfo($name, $false)
        $nf = $c.NumberFormat
        foreach ($p in $props) {
            $v = $nf.$p
            if ($v -is [string]) { $t = 's:' + (esc $v) }
            elseif ($v -is [array]) { $t = 'a:' + ($v -join ',') }
            else { $t = 'i:' + $v }
            [void]$sb.Append($name).Append("`t").Append($p).Append("`t").Append($t).Append("`n")
        }
    } catch {
        [void]$sb.Append($name).Append("`tERROR`t").Append($_.Exception.GetBaseException().GetType().FullName).Append(': ').Append($_.Exception.GetBaseException().Message).Append("`n")
    }
}
[void]$sb.Append("CLR`t").Append([Environment]::Version.ToString()).Append("`t").Append([Environment]::Is64BitProcess).Append("`n")
[IO.File]::WriteAllText((Join-Path $here 'nfi.tsv'), $sb.ToString())
Write-Output 'done'
