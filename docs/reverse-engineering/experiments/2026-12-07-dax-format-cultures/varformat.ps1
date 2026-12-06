# pivot-studio #360: does Windows' own VBA-style formatter (oleaut32 VarTokenizeFormatString + VarFormatFromTokens,
# given the LCID LocaleNameToLCID makes of the culture name) answer DAX FORMAT's grid as Desktop's engine did
# (python/tests/fixtures/dax-desktop/leftovers-405.json in pivot-studio)? No GUI. Reads cases.tsv: culture <TAB> kind
# (d = the date 2026-01-06 13:30:05, n = 1234.5, d0 = 2026-01-06) <TAB> format; writes varformat.tsv: the same three
# and the answer (UTF-16 code units in hex) or ERR:<hresult>.
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$source = @"
using System; using System.IO; using System.Runtime.InteropServices; using System.Text;
public static class VarFmt {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern int LocaleNameToLCID(string name, int flags);
    [DllImport("oleaut32.dll", CharSet = CharSet.Unicode)]
    static extern int VarTokenizeFormatString(string fmt, byte[] tok, int cbTok, int firstDay, int firstWeek, int lcid, IntPtr pcbActual);
    [DllImport("oleaut32.dll", CharSet = CharSet.Unicode)]
    static extern int VarFormatFromTokens(ref object v, string fmt, byte[] tok, int flags, [MarshalAs(UnmanagedType.BStr)] out string res, int lcid);
    static string Hex(string s) { var b = new StringBuilder(); foreach (char c in s) b.Append(((int)c).ToString("x4")); return b.Length == 0 ? "-" : b.ToString(); }
    public static void Run(string cases, string outPath) {
        var o = new StringBuilder();
        foreach (var line in File.ReadAllLines(cases)) {
            if (line.Length == 0) continue;
            var f = line.Split('\t');
            int lcid = f[0].Length == 0 ? 0x7f : LocaleNameToLCID(f[0], 0);
            object v = f[1] == "n" ? (object)1234.5 : (object)(f[1] == "d0" ? new DateTime(2026, 1, 6) : new DateTime(2026, 1, 6, 13, 30, 5));
            var tok = new byte[4096];
            string r;
            int hr = VarTokenizeFormatString(f[2], tok, tok.Length, 1, 1, lcid, IntPtr.Zero);
            if (hr != 0) r = "ERR:tok" + hr.ToString("x8");
            else {
                string s; hr = VarFormatFromTokens(ref v, f[2], tok, 0, out s, lcid);
                r = hr != 0 ? "ERR:fmt" + hr.ToString("x8") : Hex(s);
            }
            o.Append(f[0]).Append('\t').Append(f[1]).Append('\t').Append(f[2]).Append('\t').Append(lcid.ToString("x")).Append('\t').Append(r).Append('\n');
        }
        File.WriteAllText(outPath, o.ToString());
    }
}
"@
Add-Type -TypeDefinition $source -Language CSharp
[VarFmt]::Run((Join-Path $here 'cases.tsv'), (Join-Path $here 'varformat.tsv'))
Write-Output 'done'
