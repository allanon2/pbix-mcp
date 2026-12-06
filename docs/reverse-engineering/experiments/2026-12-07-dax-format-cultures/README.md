# DAX FORMAT's cultures (pivot-studio #360, #405), 2026-12-07

**Question.** Desktop 2.157's FORMAT wrote "xx-YY" as Afar ("Talaata, Qunxa Garablu 06, 2026"). Where do its
cultures come from?

**Measured (Desktop, GUI session).** A grid of 16 formats (the seven named date and time formats, a names picture,
designators, the date separator, four number formats) × 12 cultures, over loopback ADOMD on a synthetic model
(pivot-studio `tools/oracle/dax_probes_405.py`, answers in `python/tests/fixtures/dax-desktop/leftovers-405.json`).
Every name Windows gives no LCID of its own (`xx-YY`, `zz`, and `de-XX`, `en-XX`, `it-XX`, which .NET and
`ResolveLocaleName` resolve to German, English and Italian) formats exactly as `aa-ET` (Afar).

**Measured (no GUI).** `dump-cultures.ps1` → `cultures.tsv`: `LocaleNameToLCID` gives 0x1000
(LOCALE_CUSTOM_UNSPECIFIED) for every one of those names and for Afar, which has no LCID either.
`varformat.ps1` → `varformat.tsv`: oleaut32's `VarTokenizeFormatString` + `VarFormatFromTokens`, given that LCID
(0x7F for ""), on the same 192 cells (`varformat-cases.tsv`): **all 192 equal Desktop's**, ja-JP's English day and
month names in a picture, it-IT's empty designators, `h am/pm` as "13 pm" and Afar's fallback included.

**Conclusion (measured mechanism).** DAX FORMAT formats as oleaut32's VarFormat with the LCID of the culture name;
0x1000 lands on Afar. So `varformat.ps1` is an oracle for FORMAT that needs no Desktop: a port can be checked by a
differential on the NUC as #388's was. oleaut32 is closed native code: the port is behaviour-only (its answers and
the locale data `GetLocaleInfoEx` gives), never Wine's LGPL reimplementation.

Run: `./nuc_run.sh varformat.ps1 varformat.tsv <local out> <cases.tsv>` (writes only under the NUC's
`measure\dax-cultures-405`).
