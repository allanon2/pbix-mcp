# pivot-studio #360: every culture Windows knows (CultureInfo.GetCultures(AllCultures), .NET Framework 4.8 reading NLS),
# with LocaleNameToLCID's LCID, the GetLocaleInfoEx strings oleaut32's VarFormat could read, and VarFormat's own answer
# (VarTokenizeFormatString + VarFormatFromTokens at that LCID, 0x7F for "") to every probe in probes.tsv
# (value <TAB> format; value d:<ISO date-time> or n:<number>). No GUI. Writes locales.tsv:
#   culture <TAB> lcid <TAB> key <TAB> value   (key info:<lctype hex> or probe:<line no>; value UTF-16 hex, ERR:...)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$source = @"
using System; using System.Globalization; using System.IO; using System.Runtime.InteropServices; using System.Text;
public static class LocDump {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern int LocaleNameToLCID(string name, int flags);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern int GetLocaleInfoEx(string name, uint type, StringBuilder buf, int n);
    [DllImport("oleaut32.dll", CharSet = CharSet.Unicode)]
    static extern int VarTokenizeFormatString(string fmt, byte[] tok, int cbTok, int firstDay, int firstWeek, int lcid, IntPtr pcbActual);
    [DllImport("oleaut32.dll", CharSet = CharSet.Unicode)]
    static extern int VarFormatFromTokens(ref object v, string fmt, byte[] tok, int flags, [MarshalAs(UnmanagedType.BStr)] out string res, int lcid);
    static string Hex(string s) { var b = new StringBuilder(); foreach (char c in s) b.Append(((int)c).ToString("x4")); return b.Length == 0 ? "-" : b.ToString(); }
    static readonly uint[] Types = {
        0x0E, 0x0F, 0x10, 0x11, 0x12, 0x14, 0x15, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x1D, 0x1E, 0x1F, 0x20, 0x21, 0x22,
        0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x29, 0x50, 0x51, 0x79, 0x1003, 0x1006, 0x1009, 0x100B, 0x100C, 0x100D, 0x1010,
        0x2A, 0x2B, 0x2C, 0x2D, 0x2E, 0x2F, 0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37,
        0x38, 0x39, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x3F, 0x40, 0x41, 0x42, 0x43,
        0x44, 0x45, 0x46, 0x47, 0x48, 0x49, 0x4A, 0x4B, 0x4C, 0x4D, 0x4E, 0x4F, 0x5C, 0x7B };
    public static void Run(string probes, string outPath) {
        var lines = File.ReadAllLines(probes);
        var names = new System.Collections.Generic.SortedSet<string>(StringComparer.Ordinal);
        foreach (var ci in CultureInfo.GetCultures(CultureTypes.AllCultures)) names.Add(ci.Name);
        names.Add("xx-YY");
        var tok = new byte[4096];
        using (var w = new StreamWriter(outPath, false, new UTF8Encoding(false))) {
            foreach (var n in names) {
                int lcid = n.Length == 0 ? 0x7f : LocaleNameToLCID(n, 0);
                string pre = n + "\t" + lcid.ToString("x") + "\t";
                foreach (var t in Types) {
                    var b = new StringBuilder(400); int k = GetLocaleInfoEx(n, t, b, 400);
                    w.Write(pre + "info:" + t.ToString("x") + "\t" + (k == 0 ? "ERR:" + Marshal.GetLastWin32Error() : Hex(b.ToString())) + "\n");
                }
                for (int i = 0; i < lines.Length; i++) {
                    if (lines[i].Length == 0) continue;
                    var f = lines[i].Split('\t');
                    object v = f[0].StartsWith("n:") ? (object)double.Parse(f[0].Substring(2), CultureInfo.InvariantCulture)
                                                      : (object)DateTime.Parse(f[0].Substring(2), CultureInfo.InvariantCulture);
                    string r;
                    int hr = VarTokenizeFormatString(f[1], tok, tok.Length, 1, 1, lcid, IntPtr.Zero);
                    if (hr != 0) r = "ERR:tok" + hr.ToString("x8");
                    else { string s; hr = VarFormatFromTokens(ref v, f[1], tok, 0, out s, lcid); r = hr != 0 ? "ERR:fmt" + hr.ToString("x8") : Hex(s); }
                    w.Write(pre + "probe:" + i + "\t" + r + "\n");
                }
            }
        }
    }
}
"@
Add-Type -TypeDefinition $source -Language CSharp
[LocDump]::Run((Join-Path $here 'cases.tsv'), (Join-Path $here 'locales.tsv'))
Write-Output 'done'
