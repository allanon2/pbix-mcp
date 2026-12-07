# pivot-studio #360 / #405: what Windows (through .NET Framework 4.8, which reads NLS) holds for the cultures DAX's
# FORMAT was measured in, and how a name Windows doesn't know resolves. No GUI. One line per culture and property:
# culture <TAB> property <TAB> value (UTF-16 code units in hex, so no console code page can change them).
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$source = @"
using System; using System.Globalization; using System.IO; using System.Runtime.InteropServices; using System.Text;
public static class CultureDump {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern int LocaleNameToLCID(string name, int flags);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern int ResolveLocaleName(string name, StringBuilder buf, int n);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern int GetLocaleInfoEx(string name, uint type, StringBuilder buf, int n);
    static string Hex(string s) { var b = new StringBuilder(); foreach (char c in s) b.Append(((int)c).ToString("x4")); return b.Length == 0 ? "-" : b.ToString(); }
    static void Put(StringBuilder o, string c, string p, string v) { o.Append(c).Append('\t').Append(p).Append('\t').Append(v == null ? "null" : Hex(v)).Append('\n'); }
    public static void Run(string[] names, string outPath) {
        var o = new StringBuilder();
        foreach (var n in names) {
            var sb = new StringBuilder(100);
            Put(o, n, "LocaleNameToLCID", LocaleNameToLCID(n, 0).ToString("x"));
            int r = ResolveLocaleName(n, sb, 100); Put(o, n, "ResolveLocaleName", r == 0 ? "(0)" : sb.ToString());
            foreach (var t in new uint[] { 0x1F, 0x20, 0x1003, 0x28, 0x29, 0x2A, 0x2B, 0x1d, 0x1e, 0x0e, 0x0f, 0x5c, 0x7b, 0x2a }) {
                var b = new StringBuilder(200); int k = GetLocaleInfoEx(n, t, b, 200);
                Put(o, n, "GetLocaleInfoEx:" + t.ToString("x"), k == 0 ? "(err " + Marshal.GetLastWin32Error() + ")" : b.ToString());
            }
            CultureInfo ci;
            try { ci = new CultureInfo(n, false); } catch (Exception e) { Put(o, n, "CultureInfo", "ERR:" + e.GetType().Name); continue; }
            Put(o, n, "Name", ci.Name); Put(o, n, "LCID", ci.LCID.ToString("x")); Put(o, n, "EnglishName", ci.EnglishName);
            var d = ci.DateTimeFormat;
            Put(o, n, "ShortDatePattern", d.ShortDatePattern); Put(o, n, "LongDatePattern", d.LongDatePattern);
            Put(o, n, "ShortTimePattern", d.ShortTimePattern); Put(o, n, "LongTimePattern", d.LongTimePattern);
            Put(o, n, "AMDesignator", d.AMDesignator); Put(o, n, "PMDesignator", d.PMDesignator);
            Put(o, n, "DateSeparator", d.DateSeparator); Put(o, n, "TimeSeparator", d.TimeSeparator);
            Put(o, n, "DayNames", string.Join("|", d.DayNames)); Put(o, n, "AbbreviatedDayNames", string.Join("|", d.AbbreviatedDayNames));
            Put(o, n, "MonthNames", string.Join("|", d.MonthNames)); Put(o, n, "AbbreviatedMonthNames", string.Join("|", d.AbbreviatedMonthNames));
            Put(o, n, "MonthGenitiveNames", string.Join("|", d.MonthGenitiveNames));
            Put(o, n, "Calendar", d.Calendar.GetType().Name);
            var f = ci.NumberFormat;
            Put(o, n, "NumberDecimalSeparator", f.NumberDecimalSeparator); Put(o, n, "NumberGroupSeparator", f.NumberGroupSeparator);
            Put(o, n, "CurrencySymbol", f.CurrencySymbol);
        }
        File.WriteAllText(outPath, o.ToString());
    }
}
"@
Add-Type -TypeDefinition $source -Language CSharp
$names = @('', 'en-US', 'ja-JP', 'it-IT', 'aa-ET', 'aa', 'xx-YY', 'xx', 'zz-ZZ', 'qq-QQ', 'en-XX', 'de-XX', 'it-XX', 'ja-XX', 'x-bogus', 'abc', 'de-DE', 'fr-FR')
[CultureDump]::Run($names, (Join-Path $here 'cultures.tsv'))
Write-Output 'done'
