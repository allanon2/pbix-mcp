# #388's differential on .NET Framework 4.8: each case's ToString(format, culture) as UTF-16 code units in hex, or
# ERR:<exception type>:<message>. The cultures as the M engine makes them: new CultureInfo(name, false).
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$source = @"
using System;
using System.Globalization;
using System.IO;
using System.Text;
public static class NumFmt388 {
    static string Hex(string s) {
        var b = new StringBuilder();
        foreach (char c in s) b.Append(((int)c).ToString("x4"));
        return b.Length == 0 ? "-" : b.ToString();
    }
    static string Unhex(string s) {
        if (s == "-") return "";
        var b = new StringBuilder();
        for (int i = 0; i < s.Length; i += 4) b.Append((char)Convert.ToInt32(s.Substring(i, 4), 16));
        return b.ToString();
    }
    public static void Run(string casesPath, string outPath) {
        var cultures = new System.Collections.Generic.Dictionary<string, CultureInfo>();
        var outText = new StringBuilder();
        foreach (var line in File.ReadAllLines(casesPath)) {
            if (line.Length == 0) continue;
            var f = line.Split('\t');
            CultureInfo c;
            if (!cultures.TryGetValue(f[4], out c)) { c = new CultureInfo(f[4], false); cultures[f[4]] = c; }
            string fmt = Unhex(f[3]);
            string r;
            try {
                switch (f[1]) {
                    case "i": r = Hex(int.Parse(f[2], CultureInfo.InvariantCulture).ToString(fmt, c)); break;
                    case "l": r = Hex(long.Parse(f[2], CultureInfo.InvariantCulture).ToString(fmt, c)); break;
                    case "d": r = Hex(BitConverter.Int64BitsToDouble((long)Convert.ToUInt64(f[2], 16)).ToString(fmt, c)); break;
                    default: r = Hex(decimal.Parse(f[2], NumberStyles.Float, CultureInfo.InvariantCulture).ToString(fmt, c)); break;
                }
            } catch (Exception e) {
                r = "ERR:" + e.GetType().Name + ":" + e.Message.Replace("\t", " ").Replace("\r", " ").Replace("\n", " ");
            }
            outText.Append(f[0]).Append('\t').Append(r).Append('\n');
        }
        File.WriteAllText(outPath, outText.ToString());
    }
}
"@
Add-Type -TypeDefinition $source -Language CSharp
[NumFmt388]::Run((Join-Path $here 'cases.tsv'), (Join-Path $here 'results.tsv'))
Write-Output ('done ' + [Environment]::Version + ' x64=' + [Environment]::Is64BitProcess)
