# pivot-studio #360: oleaut32's VarFormat (VarTokenizeFormatString + VarFormatFromTokens) on every case of cases.tsv
# (value <TAB> format; value d:<ISO date-time> or n:<number>) in each culture of cultures.txt (one name per line, ""
# written as -), at LocaleNameToLCID's LCID (0x7F for ""). No GUI. Writes grid.tsv: culture <TAB> case line <TAB> answer
# (UTF-16 hex, or ERR:<stage><hresult>).
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$source = @"
using System; using System.Globalization; using System.IO; using System.Runtime.InteropServices; using System.Text;
public static class VarGrid {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern int LocaleNameToLCID(string name, int flags);
    [DllImport("oleaut32.dll", CharSet = CharSet.Unicode)]
    static extern int VarTokenizeFormatString(string fmt, byte[] tok, int cbTok, int firstDay, int firstWeek, int lcid, IntPtr pcbActual);
    [DllImport("oleaut32.dll", CharSet = CharSet.Unicode)]
    static extern int VarFormatFromTokens(ref object v, string fmt, byte[] tok, int flags, [MarshalAs(UnmanagedType.BStr)] out string res, int lcid);
    static string Hex(string s) { var b = new StringBuilder(); foreach (char c in s) b.Append(((int)c).ToString("x4")); return b.Length == 0 ? "-" : b.ToString(); }
    public static void Run(string cases, string cultures, string outPath) {
        var lines = File.ReadAllLines(cases); var tok = new byte[4096];
        using (var w = new StreamWriter(outPath, false, new UTF8Encoding(false))) {
            foreach (var cl in File.ReadAllLines(cultures)) {
                if (cl.Length == 0) continue;
                string n = cl == "-" ? "" : cl;
                int lcid = n.Length == 0 ? 0x7f : LocaleNameToLCID(n, 0);
                for (int i = 0; i < lines.Length; i++) {
                    if (lines[i].Length == 0) continue;
                    var f = lines[i].Split('\t');
                    object v = f[0].StartsWith("n:") ? (object)double.Parse(f[0].Substring(2), CultureInfo.InvariantCulture)
                                                      : (object)DateTime.Parse(f[0].Substring(2), CultureInfo.InvariantCulture);
                    string r; int hr = VarTokenizeFormatString(f[1], tok, tok.Length, 1, 1, lcid, IntPtr.Zero);
                    if (hr != 0) r = "ERR:tok" + hr.ToString("x8");
                    else { string s; hr = VarFormatFromTokens(ref v, f[1], tok, 0, out s, lcid); r = hr != 0 ? "ERR:fmt" + hr.ToString("x8") : Hex(s); }
                    w.Write(cl + "\t" + i + "\t" + r + "\n");
                }
            }
        }
    }
}
"@
Add-Type -TypeDefinition $source -Language CSharp
[VarGrid]::Run((Join-Path $here 'cases.tsv'), (Join-Path $here 'cultures.txt'), (Join-Path $here 'grid.tsv'))
Write-Output 'done'
