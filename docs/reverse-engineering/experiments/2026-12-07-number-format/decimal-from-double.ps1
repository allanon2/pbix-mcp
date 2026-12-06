# #388 review: DoubleNumberValue.TryGetDecimal's (decimal)double on whole doubles past a long, as .NET Framework 4.8
# converts them: one line per case, the double's bits (hex) and the decimal's invariant "G" text, or ERR:<type>.
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$source = @"
using System; using System.Globalization; using System.IO; using System.Text;
public static class DecFromR8 {
    public static void Run(string casesPath, string outPath) {
        var o = new StringBuilder();
        foreach (var line in File.ReadAllLines(casesPath)) {
            if (line.Length == 0) continue;
            double d = BitConverter.Int64BitsToDouble((long)Convert.ToUInt64(line, 16));
            string r;
            try { r = ((decimal)d).ToString("G", CultureInfo.InvariantCulture); }
            catch (Exception e) { r = "ERR:" + e.GetType().Name; }
            o.Append(line).Append('\t').Append(r).Append('\n');
        }
        File.WriteAllText(outPath, o.ToString());
    }
}
"@
Add-Type -TypeDefinition $source -Language CSharp
[DecFromR8]::Run((Join-Path $here 'cases.tsv'), (Join-Path $here 'decimal-from-double.tsv'))
Write-Output 'done'
