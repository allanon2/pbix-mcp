# pivot-studio #360: what LocaleNameToLCID answers for culture names as DAX FORMAT's third argument may write them
# (Desktop 2.157: "en_US" formats as en-US; " en-US" and "zh-CHS" are "The locale name specified in FORMAT is not
# supported because 'The parameter is incorrect.'"). No GUI. Writes names.tsv: the name (UTF-16 hex), the LCID (hex),
# GetLastError, and ResolveLocaleName's answer.
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$source = @"
using System; using System.IO; using System.Runtime.InteropServices; using System.Text;
public static class Names {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern int LocaleNameToLCID(string name, int flags);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern int ResolveLocaleName(string name, StringBuilder buf, int n);
    static string Hex(string s) { var b = new StringBuilder(); foreach (char c in s) b.Append(((int)c).ToString("x4")); return b.Length == 0 ? "-" : b.ToString(); }
    public static void Run(string[] names, string outPath) {
        var o = new StringBuilder();
        foreach (var n in names) {
            int lcid = LocaleNameToLCID(n, 0); int err = Marshal.GetLastWin32Error();
            var sb = new StringBuilder(100); int r = ResolveLocaleName(n, sb, 100);
            o.Append(Hex(n)).Append('\t').Append(lcid.ToString("x")).Append('\t').Append(lcid == 0 ? err : 0)
             .Append('\t').Append(r == 0 ? "(0)" : sb.ToString()).Append('\n');
        }
        File.WriteAllText(outPath, o.ToString());
    }
}
"@
Add-Type -TypeDefinition $source -Language CSharp
$names = @('en_US', ' en-US', 'en-US ', 'zh-CHS', 'zh-CHT', 'EN_us', 'de_DE', 'de-DE_phoneb', 'de_DE_phoneb', 'en-US-x', 'en--US',
  'en-', '-', '_', 'en US', 'en.US', 'en-US.UTF-8', 'en-US@x', 'zh-Hans', 'zh-Hant', 'zh-CN', 'sr-Latn-RS', 'sr_Latn_RS',
  'x-bogus', 'xx-YY', 'xx_YY', 'abcdefghi', 'a', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
  'en-US-u-ca-gregory', 'ja-JP-u-ca-japanese', 'en-GB-oed', 'i-klingon', 'qps-ploc', 'en-001', 'es-419', '1234', 'en-123',
  'de-AT_x', 'en_us_', 'en-US_')
[Names]::Run($names, (Join-Path $here 'names.tsv'))
Write-Output 'done'
