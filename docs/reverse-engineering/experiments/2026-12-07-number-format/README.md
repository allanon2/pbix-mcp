# Number.ToText's formats: a differential against .NET Framework 4.8 (pivot-studio #388)

`src/pbix_mcp/m/numfmt.py` translates the CLR's native formatter (dotnet/coreclr v2.0.0 `number.cpp`, MIT).
.NET Framework formats a double in native code, with the C runtime's `_ecvt` for its digits, so the port is checked
against the real API on Windows (the NUC: .NET 4.0.30319.42000, x64, as Power BI Desktop's mashup container).

1. `dump-nfi.ps1` → `nfi.tsv`: the NumberFormatInfo of `""`, `en-US`, `en-AU`, `en` from
   `new CultureInfo(name, false)` (the M engine's `CultureService.CreateCultureInfo`).
2. `gen_cases.py` (seeded): 188,454 cases. A: 20,000 doubles × E14, E16, R (the digits at 15 and 17, and R's check);
   B: 243 standard formats × every kind; C: 1,590 custom formats (1,500 fuzzed) on samples of each kind; D: a whole
   number as Int32 and as Double in every format.
3. `nuc_run.sh run.ps1 results.tsv RESULTS CASES`: `run.ps1` compiles a C# loop (Add-Type) that calls
   `ToString(format, culture)` per case; UTF-16 hex out, or `ERR:<type>:<message>`.
4. `compare.py CASES RESULTS`: the port on every case, mismatches only, then a VERDICT.
5. `mutants.py CASES RESULTS [IDS]`: eight planted bugs, each must fail; IDS lists the cases some mutant fails.
6. `make_fixture.py`: every 40th case plus those, into `tests/fixtures/numfmt_net48.tsv` (10,671 cases).

**Measured (2026-12-07):** 188,454 of 188,454 match; 8 of 8 mutants killed. `_ecvt` rounds an exact tie half away
from zero (a half-even mutant fails 220 cases), and R's 15-digit check is the CLR's own lossy `NumberToDouble` (an
exact parse fails 59). Section D: an Int32 and a Double write the same text for a whole number in every format but
D, X (a Double raises; Number.ToText sends them to Int64) and R (an Int32 raises, with or without a precision; Desktop
maps an exact "R" to "G" first).
