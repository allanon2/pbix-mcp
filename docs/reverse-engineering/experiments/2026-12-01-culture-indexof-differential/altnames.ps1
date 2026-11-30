# pivot-studio #105 (C5): which alternate sort names .NET Framework's CultureInfo accepts, as Power Query makes them
# (new CultureInfo(name, false), then its "Unknown " English-name check) and GetCultureInfo; one line per name.
$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$names = @('de-DE_phoneb','DE-de_PHONEB','es-ES_tradnl','hu-HU_technl','ka-GE_modern','zh-CN_stroke','zh-SG_stroke','zh-TW_pronun','zh-HK_radstr','zh-MO_radstr','zh-MO_stroke','zh-TW_radstr','ja-JP_radstr','ja-JP_unicod','ko-KR_unicod','zh-HK_stroke','x-IV_mathan','de-DE_nope','en-US_phoneb','de_phoneb','de-de-phoneb','zh-CHS','zh-CHT','en-US-x-test','x-iv','iv','EN-us')
$w = New-Object IO.StreamWriter((Join-Path $dir 'altnames.tsv'), $false, (New-Object Text.UTF8Encoding $false))
foreach ($n in $names) {
    $ctor = ''; $get = ''
    try { $c = New-Object Globalization.CultureInfo($n, $false); $ctor = 'ok|' + $c.Name + '|' + $c.EnglishName + '|' + $c.CompareInfo.Name + '|' + $c.IsNeutralCulture + '|' + $c.CompareInfo.Compare("ä", "ae") }
    catch { $ctor = 'ERR ' + $_.Exception.InnerException.GetType().Name }
    try { $g = [Globalization.CultureInfo]::GetCultureInfo($n); $get = 'ok|' + $g.Name }
    catch { $get = 'ERR ' + $_.Exception.InnerException.GetType().Name }
    $w.WriteLine($n + "`t" + $ctor + "`t" + $get)
}
$w.Close()
'VERDICT names=' + $names.Count
