"""DAX FORMAT in a culture, as Power BI Desktop 2.157 formats it: oleaut32's VarFormat at the culture's LCID
(pbix_mcp.dax.varformat, pivot-studio #360).

- DESKTOP: Desktop's own answers, over loopback ADOMD on this model: 12 cultures x 16 formats (pivot-studio
  python/tests/fixtures/dax-desktop/leftovers-405.json, tools/oracle/dax_probes_405.py, 2026-12-07) and #360's four
  (merge-0-9-154.json, 2026-12-06). Asked by the query route; rows exactly as Desktop sent them.
- tests/fixtures/varformat_grid.tsv: VarFormat's own answers (Windows 10.0.26300, 2026-12-07; it equals Desktop on
  all 192 cells above): random and chosen date pictures in 15 cultures, number pictures and the named formats. The
  port must give each, or refuse (a picture it doesn't port), and refuse no more than it does now.
- The refusals: a name LocaleNameToLCID gives LCID 0 (VarFormat's host locale) and Thai (the Buddhist era)."""
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from pbix_mcp import server as S
from pbix_mcp.builder import PBIXBuilder
from pbix_mcp.dax import varformat as V
from pbix_mcp.dax.engine import _as_number, _is_number_format

DESKTOP = json.loads(r"""{
 "fmt_invariant": [
  "EVALUATE ROW(\"ld\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"\"), \"sd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Date\", \"\"), \"lt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Time\", \"\"), \"gd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"General Date\", \"\"), \"md\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Date\", \"\"), \"mt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Time\", \"\"), \"st\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Time\", \"\"), \"names\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"dddd ddd mmmm mmm\", \"\"), \"ampm\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"hh:nn AMPM\", \"\"), \"ap\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h am/pm a/p\", \"\"), \"sep\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"d/m/yyyy\", \"\"), \"num\", FORMAT(1234.5, \"#,##0.00\", \"\"), \"std\", FORMAT(1234.5, \"Standard\", \"\"), \"cur\", FORMAT(1234.5, \"Currency\", \"\"), \"pct\", FORMAT(1234.5, \"Percent\", \"\"), \"gd0\", FORMAT(DATE(2026,1,6), \"General Date\", \"\"))",
  {
   "columns": [
    "[ld]",
    "[sd]",
    "[lt]",
    "[gd]",
    "[md]",
    "[mt]",
    "[st]",
    "[names]",
    "[ampm]",
    "[ap]",
    "[sep]",
    "[num]",
    "[std]",
    "[cur]",
    "[pct]",
    "[gd0]"
   ],
   "rows": [
    [
     "Tuesday, 06 January 2026",
     "01/06/2026",
     "13:30:05",
     "01/06/2026 13:30:05",
     "06-Jan-26",
     "01:30 PM",
     "13:30",
     "Tuesday Tue January Jan",
     "01:30 PM",
     "13 pm p",
     "6/1/2026",
     "1,234.50",
     "1,234.50",
     "¤1,234.50",
     "123450.00%",
     "01/06/2026"
    ]
   ]
  }
 ],
 "fmt_ja_jp": [
  "EVALUATE ROW(\"ld\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"ja-JP\"), \"sd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Date\", \"ja-JP\"), \"lt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Time\", \"ja-JP\"), \"gd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"General Date\", \"ja-JP\"), \"md\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Date\", \"ja-JP\"), \"mt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Time\", \"ja-JP\"), \"st\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Time\", \"ja-JP\"), \"names\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"dddd ddd mmmm mmm\", \"ja-JP\"), \"ampm\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"hh:nn AMPM\", \"ja-JP\"), \"ap\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h am/pm a/p\", \"ja-JP\"), \"sep\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"d/m/yyyy\", \"ja-JP\"), \"num\", FORMAT(1234.5, \"#,##0.00\", \"ja-JP\"), \"std\", FORMAT(1234.5, \"Standard\", \"ja-JP\"), \"cur\", FORMAT(1234.5, \"Currency\", \"ja-JP\"), \"pct\", FORMAT(1234.5, \"Percent\", \"ja-JP\"), \"gd0\", FORMAT(DATE(2026,1,6), \"General Date\", \"ja-JP\"))",
  {
   "columns": [
    "[ld]",
    "[sd]",
    "[lt]",
    "[gd]",
    "[md]",
    "[mt]",
    "[st]",
    "[names]",
    "[ampm]",
    "[ap]",
    "[sep]",
    "[num]",
    "[std]",
    "[cur]",
    "[pct]",
    "[gd0]"
   ],
   "rows": [
    [
     "2026年1月6日",
     "2026/01/06",
     "13:30:05",
     "2026/01/06 13:30:05",
     "26-01-06",
     "01:30 午後",
     "13:30",
     "Tuesday Tue January Jan",
     "01:30 午後",
     "13 pm p",
     "6/1/2026",
     "1,234.50",
     "1,234.50",
     "¥1,235",
     "123450.00%",
     "2026/01/06"
    ]
   ]
  }
 ],
 "fmt_it_it": [
  "EVALUATE ROW(\"ld\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"it-IT\"), \"sd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Date\", \"it-IT\"), \"lt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Time\", \"it-IT\"), \"gd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"General Date\", \"it-IT\"), \"md\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Date\", \"it-IT\"), \"mt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Time\", \"it-IT\"), \"st\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Time\", \"it-IT\"), \"names\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"dddd ddd mmmm mmm\", \"it-IT\"), \"ampm\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"hh:nn AMPM\", \"it-IT\"), \"ap\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h am/pm a/p\", \"it-IT\"), \"sep\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"d/m/yyyy\", \"it-IT\"), \"num\", FORMAT(1234.5, \"#,##0.00\", \"it-IT\"), \"std\", FORMAT(1234.5, \"Standard\", \"it-IT\"), \"cur\", FORMAT(1234.5, \"Currency\", \"it-IT\"), \"pct\", FORMAT(1234.5, \"Percent\", \"it-IT\"), \"gd0\", FORMAT(DATE(2026,1,6), \"General Date\", \"it-IT\"))",
  {
   "columns": [
    "[ld]",
    "[sd]",
    "[lt]",
    "[gd]",
    "[md]",
    "[mt]",
    "[st]",
    "[names]",
    "[ampm]",
    "[ap]",
    "[sep]",
    "[num]",
    "[std]",
    "[cur]",
    "[pct]",
    "[gd0]"
   ],
   "rows": [
    [
     "martedì 6 gennaio 2026",
     "06/01/2026",
     "13:30:05",
     "06/01/2026 13:30:05",
     "06-gen-26",
     "01:30 ",
     "13:30",
     "martedì mar gennaio gen",
     "01:30 ",
     "13 pm p",
     "6/1/2026",
     "1.234,50",
     "1.234,50",
     "1.234,50 €",
     "123450,00%",
     "06/01/2026"
    ]
   ]
  }
 ],
 "fmt_aa_et": [
  "EVALUATE ROW(\"ld\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"aa-ET\"), \"sd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Date\", \"aa-ET\"), \"lt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Time\", \"aa-ET\"), \"gd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"General Date\", \"aa-ET\"), \"md\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Date\", \"aa-ET\"), \"mt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Time\", \"aa-ET\"), \"st\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Time\", \"aa-ET\"), \"names\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"dddd ddd mmmm mmm\", \"aa-ET\"), \"ampm\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"hh:nn AMPM\", \"aa-ET\"), \"ap\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h am/pm a/p\", \"aa-ET\"), \"sep\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"d/m/yyyy\", \"aa-ET\"), \"num\", FORMAT(1234.5, \"#,##0.00\", \"aa-ET\"), \"std\", FORMAT(1234.5, \"Standard\", \"aa-ET\"), \"cur\", FORMAT(1234.5, \"Currency\", \"aa-ET\"), \"pct\", FORMAT(1234.5, \"Percent\", \"aa-ET\"), \"gd0\", FORMAT(DATE(2026,1,6), \"General Date\", \"aa-ET\"))",
  {
   "columns": [
    "[ld]",
    "[sd]",
    "[lt]",
    "[gd]",
    "[md]",
    "[mt]",
    "[st]",
    "[names]",
    "[ampm]",
    "[ap]",
    "[sep]",
    "[num]",
    "[std]",
    "[cur]",
    "[pct]",
    "[gd0]"
   ],
   "rows": [
    [
     "Talaata, Qunxa Garablu 06, 2026",
     "06/01/2026",
     "1:30:05 carra",
     "06/01/2026 1:30:05 carra",
     "06-Qun-26",
     "01:30 carra",
     "13:30",
     "Talaata Tal Qunxa Garablu Qun",
     "01:30 carra",
     "13 pm p",
     "6/1/2026",
     "1,234.50",
     "1,234.50",
     "Br1,234.50",
     "123450.00%",
     "06/01/2026"
    ]
   ]
  }
 ],
 "fmt_xx_yy": [
  "EVALUATE ROW(\"ld\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"xx-YY\"), \"sd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Date\", \"xx-YY\"), \"lt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Time\", \"xx-YY\"), \"gd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"General Date\", \"xx-YY\"), \"md\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Date\", \"xx-YY\"), \"mt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Time\", \"xx-YY\"), \"st\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Time\", \"xx-YY\"), \"names\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"dddd ddd mmmm mmm\", \"xx-YY\"), \"ampm\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"hh:nn AMPM\", \"xx-YY\"), \"ap\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h am/pm a/p\", \"xx-YY\"), \"sep\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"d/m/yyyy\", \"xx-YY\"), \"num\", FORMAT(1234.5, \"#,##0.00\", \"xx-YY\"), \"std\", FORMAT(1234.5, \"Standard\", \"xx-YY\"), \"cur\", FORMAT(1234.5, \"Currency\", \"xx-YY\"), \"pct\", FORMAT(1234.5, \"Percent\", \"xx-YY\"), \"gd0\", FORMAT(DATE(2026,1,6), \"General Date\", \"xx-YY\"))",
  {
   "columns": [
    "[ld]",
    "[sd]",
    "[lt]",
    "[gd]",
    "[md]",
    "[mt]",
    "[st]",
    "[names]",
    "[ampm]",
    "[ap]",
    "[sep]",
    "[num]",
    "[std]",
    "[cur]",
    "[pct]",
    "[gd0]"
   ],
   "rows": [
    [
     "Talaata, Qunxa Garablu 06, 2026",
     "06/01/2026",
     "1:30:05 carra",
     "06/01/2026 1:30:05 carra",
     "06-Qun-26",
     "01:30 carra",
     "13:30",
     "Talaata Tal Qunxa Garablu Qun",
     "01:30 carra",
     "13 pm p",
     "6/1/2026",
     "1,234.50",
     "1,234.50",
     "Br1,234.50",
     "123450.00%",
     "06/01/2026"
    ]
   ]
  }
 ],
 "fmt_de_xx": [
  "EVALUATE ROW(\"ld\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"de-XX\"), \"sd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Date\", \"de-XX\"), \"lt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Time\", \"de-XX\"), \"gd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"General Date\", \"de-XX\"), \"md\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Date\", \"de-XX\"), \"mt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Time\", \"de-XX\"), \"st\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Time\", \"de-XX\"), \"names\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"dddd ddd mmmm mmm\", \"de-XX\"), \"ampm\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"hh:nn AMPM\", \"de-XX\"), \"ap\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h am/pm a/p\", \"de-XX\"), \"sep\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"d/m/yyyy\", \"de-XX\"), \"num\", FORMAT(1234.5, \"#,##0.00\", \"de-XX\"), \"std\", FORMAT(1234.5, \"Standard\", \"de-XX\"), \"cur\", FORMAT(1234.5, \"Currency\", \"de-XX\"), \"pct\", FORMAT(1234.5, \"Percent\", \"de-XX\"), \"gd0\", FORMAT(DATE(2026,1,6), \"General Date\", \"de-XX\"))",
  {
   "columns": [
    "[ld]",
    "[sd]",
    "[lt]",
    "[gd]",
    "[md]",
    "[mt]",
    "[st]",
    "[names]",
    "[ampm]",
    "[ap]",
    "[sep]",
    "[num]",
    "[std]",
    "[cur]",
    "[pct]",
    "[gd0]"
   ],
   "rows": [
    [
     "Talaata, Qunxa Garablu 06, 2026",
     "06/01/2026",
     "1:30:05 carra",
     "06/01/2026 1:30:05 carra",
     "06-Qun-26",
     "01:30 carra",
     "13:30",
     "Talaata Tal Qunxa Garablu Qun",
     "01:30 carra",
     "13 pm p",
     "6/1/2026",
     "1,234.50",
     "1,234.50",
     "Br1,234.50",
     "123450.00%",
     "06/01/2026"
    ]
   ]
  }
 ],
 "fmt_en_xx": [
  "EVALUATE ROW(\"ld\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"en-XX\"), \"sd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Date\", \"en-XX\"), \"lt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Time\", \"en-XX\"), \"gd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"General Date\", \"en-XX\"), \"md\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Date\", \"en-XX\"), \"mt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Time\", \"en-XX\"), \"st\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Time\", \"en-XX\"), \"names\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"dddd ddd mmmm mmm\", \"en-XX\"), \"ampm\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"hh:nn AMPM\", \"en-XX\"), \"ap\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h am/pm a/p\", \"en-XX\"), \"sep\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"d/m/yyyy\", \"en-XX\"), \"num\", FORMAT(1234.5, \"#,##0.00\", \"en-XX\"), \"std\", FORMAT(1234.5, \"Standard\", \"en-XX\"), \"cur\", FORMAT(1234.5, \"Currency\", \"en-XX\"), \"pct\", FORMAT(1234.5, \"Percent\", \"en-XX\"), \"gd0\", FORMAT(DATE(2026,1,6), \"General Date\", \"en-XX\"))",
  {
   "columns": [
    "[ld]",
    "[sd]",
    "[lt]",
    "[gd]",
    "[md]",
    "[mt]",
    "[st]",
    "[names]",
    "[ampm]",
    "[ap]",
    "[sep]",
    "[num]",
    "[std]",
    "[cur]",
    "[pct]",
    "[gd0]"
   ],
   "rows": [
    [
     "Talaata, Qunxa Garablu 06, 2026",
     "06/01/2026",
     "1:30:05 carra",
     "06/01/2026 1:30:05 carra",
     "06-Qun-26",
     "01:30 carra",
     "13:30",
     "Talaata Tal Qunxa Garablu Qun",
     "01:30 carra",
     "13 pm p",
     "6/1/2026",
     "1,234.50",
     "1,234.50",
     "Br1,234.50",
     "123450.00%",
     "06/01/2026"
    ]
   ]
  }
 ],
 "fmt_it_xx": [
  "EVALUATE ROW(\"ld\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"it-XX\"), \"sd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Date\", \"it-XX\"), \"lt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Time\", \"it-XX\"), \"gd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"General Date\", \"it-XX\"), \"md\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Date\", \"it-XX\"), \"mt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Time\", \"it-XX\"), \"st\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Time\", \"it-XX\"), \"names\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"dddd ddd mmmm mmm\", \"it-XX\"), \"ampm\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"hh:nn AMPM\", \"it-XX\"), \"ap\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h am/pm a/p\", \"it-XX\"), \"sep\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"d/m/yyyy\", \"it-XX\"), \"num\", FORMAT(1234.5, \"#,##0.00\", \"it-XX\"), \"std\", FORMAT(1234.5, \"Standard\", \"it-XX\"), \"cur\", FORMAT(1234.5, \"Currency\", \"it-XX\"), \"pct\", FORMAT(1234.5, \"Percent\", \"it-XX\"), \"gd0\", FORMAT(DATE(2026,1,6), \"General Date\", \"it-XX\"))",
  {
   "columns": [
    "[ld]",
    "[sd]",
    "[lt]",
    "[gd]",
    "[md]",
    "[mt]",
    "[st]",
    "[names]",
    "[ampm]",
    "[ap]",
    "[sep]",
    "[num]",
    "[std]",
    "[cur]",
    "[pct]",
    "[gd0]"
   ],
   "rows": [
    [
     "Talaata, Qunxa Garablu 06, 2026",
     "06/01/2026",
     "1:30:05 carra",
     "06/01/2026 1:30:05 carra",
     "06-Qun-26",
     "01:30 carra",
     "13:30",
     "Talaata Tal Qunxa Garablu Qun",
     "01:30 carra",
     "13 pm p",
     "6/1/2026",
     "1,234.50",
     "1,234.50",
     "Br1,234.50",
     "123450.00%",
     "06/01/2026"
    ]
   ]
  }
 ],
 "fmt_zz": [
  "EVALUATE ROW(\"ld\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"zz\"), \"sd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Date\", \"zz\"), \"lt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Time\", \"zz\"), \"gd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"General Date\", \"zz\"), \"md\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Date\", \"zz\"), \"mt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Time\", \"zz\"), \"st\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Time\", \"zz\"), \"names\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"dddd ddd mmmm mmm\", \"zz\"), \"ampm\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"hh:nn AMPM\", \"zz\"), \"ap\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h am/pm a/p\", \"zz\"), \"sep\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"d/m/yyyy\", \"zz\"), \"num\", FORMAT(1234.5, \"#,##0.00\", \"zz\"), \"std\", FORMAT(1234.5, \"Standard\", \"zz\"), \"cur\", FORMAT(1234.5, \"Currency\", \"zz\"), \"pct\", FORMAT(1234.5, \"Percent\", \"zz\"), \"gd0\", FORMAT(DATE(2026,1,6), \"General Date\", \"zz\"))",
  {
   "columns": [
    "[ld]",
    "[sd]",
    "[lt]",
    "[gd]",
    "[md]",
    "[mt]",
    "[st]",
    "[names]",
    "[ampm]",
    "[ap]",
    "[sep]",
    "[num]",
    "[std]",
    "[cur]",
    "[pct]",
    "[gd0]"
   ],
   "rows": [
    [
     "Talaata, Qunxa Garablu 06, 2026",
     "06/01/2026",
     "1:30:05 carra",
     "06/01/2026 1:30:05 carra",
     "06-Qun-26",
     "01:30 carra",
     "13:30",
     "Talaata Tal Qunxa Garablu Qun",
     "01:30 carra",
     "13 pm p",
     "6/1/2026",
     "1,234.50",
     "1,234.50",
     "Br1,234.50",
     "123450.00%",
     "06/01/2026"
    ]
   ]
  }
 ],
 "fmt_de_de": [
  "EVALUATE ROW(\"ld\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"de-DE\"), \"sd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Date\", \"de-DE\"), \"lt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Time\", \"de-DE\"), \"gd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"General Date\", \"de-DE\"), \"md\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Date\", \"de-DE\"), \"mt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Time\", \"de-DE\"), \"st\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Time\", \"de-DE\"), \"names\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"dddd ddd mmmm mmm\", \"de-DE\"), \"ampm\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"hh:nn AMPM\", \"de-DE\"), \"ap\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h am/pm a/p\", \"de-DE\"), \"sep\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"d/m/yyyy\", \"de-DE\"), \"num\", FORMAT(1234.5, \"#,##0.00\", \"de-DE\"), \"std\", FORMAT(1234.5, \"Standard\", \"de-DE\"), \"cur\", FORMAT(1234.5, \"Currency\", \"de-DE\"), \"pct\", FORMAT(1234.5, \"Percent\", \"de-DE\"), \"gd0\", FORMAT(DATE(2026,1,6), \"General Date\", \"de-DE\"))",
  {
   "columns": [
    "[ld]",
    "[sd]",
    "[lt]",
    "[gd]",
    "[md]",
    "[mt]",
    "[st]",
    "[names]",
    "[ampm]",
    "[ap]",
    "[sep]",
    "[num]",
    "[std]",
    "[cur]",
    "[pct]",
    "[gd0]"
   ],
   "rows": [
    [
     "Dienstag, 6. Januar 2026",
     "06.01.2026",
     "13:30:05",
     "06.01.2026 13:30:05",
     "06. Jan. 26",
     "01:30 ",
     "13:30",
     "Dienstag Di Januar Jan",
     "01:30 ",
     "13 pm p",
     "6.1.2026",
     "1.234,50",
     "1.234,50",
     "1.234,50 €",
     "123450,00%",
     "06.01.2026"
    ]
   ]
  }
 ],
 "fmt_fr_fr": [
  "EVALUATE ROW(\"ld\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"fr-FR\"), \"sd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Date\", \"fr-FR\"), \"lt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Time\", \"fr-FR\"), \"gd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"General Date\", \"fr-FR\"), \"md\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Date\", \"fr-FR\"), \"mt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Time\", \"fr-FR\"), \"st\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Time\", \"fr-FR\"), \"names\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"dddd ddd mmmm mmm\", \"fr-FR\"), \"ampm\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"hh:nn AMPM\", \"fr-FR\"), \"ap\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h am/pm a/p\", \"fr-FR\"), \"sep\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"d/m/yyyy\", \"fr-FR\"), \"num\", FORMAT(1234.5, \"#,##0.00\", \"fr-FR\"), \"std\", FORMAT(1234.5, \"Standard\", \"fr-FR\"), \"cur\", FORMAT(1234.5, \"Currency\", \"fr-FR\"), \"pct\", FORMAT(1234.5, \"Percent\", \"fr-FR\"), \"gd0\", FORMAT(DATE(2026,1,6), \"General Date\", \"fr-FR\"))",
  {
   "columns": [
    "[ld]",
    "[sd]",
    "[lt]",
    "[gd]",
    "[md]",
    "[mt]",
    "[st]",
    "[names]",
    "[ampm]",
    "[ap]",
    "[sep]",
    "[num]",
    "[std]",
    "[cur]",
    "[pct]",
    "[gd0]"
   ],
   "rows": [
    [
     "mardi 6 janvier 2026",
     "06/01/2026",
     "13:30:05",
     "06/01/2026 13:30:05",
     "06-janv-26",
     "01:30 ",
     "13:30",
     "mardi mar. janvier janv",
     "01:30 ",
     "13 pm p",
     "6/1/2026",
     "1 234,50",
     "1 234,50",
     "1 234,50 €",
     "123450,00%",
     "06/01/2026"
    ]
   ]
  }
 ],
 "fmt_en_us": [
  "EVALUATE ROW(\"ld\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"en-US\"), \"sd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Date\", \"en-US\"), \"lt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Time\", \"en-US\"), \"gd\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"General Date\", \"en-US\"), \"md\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Date\", \"en-US\"), \"mt\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Time\", \"en-US\"), \"st\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Time\", \"en-US\"), \"names\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"dddd ddd mmmm mmm\", \"en-US\"), \"ampm\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"hh:nn AMPM\", \"en-US\"), \"ap\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h am/pm a/p\", \"en-US\"), \"sep\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"d/m/yyyy\", \"en-US\"), \"num\", FORMAT(1234.5, \"#,##0.00\", \"en-US\"), \"std\", FORMAT(1234.5, \"Standard\", \"en-US\"), \"cur\", FORMAT(1234.5, \"Currency\", \"en-US\"), \"pct\", FORMAT(1234.5, \"Percent\", \"en-US\"), \"gd0\", FORMAT(DATE(2026,1,6), \"General Date\", \"en-US\"))",
  {
   "columns": [
    "[ld]",
    "[sd]",
    "[lt]",
    "[gd]",
    "[md]",
    "[mt]",
    "[st]",
    "[names]",
    "[ampm]",
    "[ap]",
    "[sep]",
    "[num]",
    "[std]",
    "[cur]",
    "[pct]",
    "[gd0]"
   ],
   "rows": [
    [
     "Tuesday, January 6, 2026",
     "1/6/2026",
     "1:30:05 PM",
     "1/6/2026 1:30:05 PM",
     "06-Jan-26",
     "01:30 PM",
     "13:30",
     "Tuesday Tue January Jan",
     "01:30 PM",
     "13 pm p",
     "6/1/2026",
     "1,234.50",
     "1,234.50",
     "$1,234.50",
     "123450.00%",
     "1/6/2026"
    ]
   ]
  }
 ],
 "merge_fmt_ja_long": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6), \"Long Date\", \"ja-JP\"))",
  {
   "columns": [
    "[v]"
   ],
   "rows": [
    [
     "2026年1月6日"
    ]
   ]
  }
 ],
 "merge_fmt_it_names": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6), \"dddd d mmmm yyyy\", \"it-IT\"))",
  {
   "columns": [
    "[v]"
   ],
   "rows": [
    [
     "martedì 6 gennaio 2026"
    ]
   ]
  }
 ],
 "merge_fmt_invariant_long": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6), \"Long Date\", \"\"))",
  {
   "columns": [
    "[v]"
   ],
   "rows": [
    [
     "Tuesday, 06 January 2026"
    ]
   ]
  }
 ],
 "merge_fmt_unknown_long": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6), \"Long Date\", \"xx-YY\"))",
  {
   "columns": [
    "[v]"
   ],
   "rows": [
    [
     "Talaata, Qunxa Garablu 06, 2026"
    ]
   ]
  }
 ]
}""")
GRID = Path(__file__).parent / "fixtures" / "varformat_grid.tsv"


@pytest.fixture(scope="module")
def alias(tmp_path_factory):
    b = PBIXBuilder("fmt360")
    cols = [("Rank", "Int64"), ("Name", "String")]
    b.add_table("Opp", [{"name": c, "data_type": t} for c, t in cols], rows=[{"Rank": 1, "Name": "a"}])
    b.add_page("Page 1")
    path = tmp_path_factory.mktemp("fmt360") / "fmt360.pbix"
    path.write_bytes(b.build())
    S.pbix_open(str(path), alias="fmt360")
    return "fmt360"


def _ask(alias, dax):
    r = S.pbix_execute_query(alias, dax)
    return json.loads(r) if isinstance(r, str) else r


@pytest.mark.parametrize("name", sorted(DESKTOP))
def test_as_desktop_formats(alias, name):
    dax, want = DESKTOP[name]
    got = _ask(alias, dax)
    assert got.get("success"), got.get("message")
    t = got["data"]["tables"][0]
    assert [c["name"] for c in t["columns"]] == want["columns"]
    assert t["rows"] == want["rows"]


def _port(culture, value, picture):
    loc = V.resolve(culture)
    if value.startswith("d:") and not _is_number_format(picture):
        return V.format_date(datetime.fromisoformat(value[2:]), picture, loc)
    num = Decimal(value[2:]) if value.startswith("n:") else Decimal(repr(_as_number(datetime.fromisoformat(value[2:]))))
    return V.format_number(num, picture, loc)


# number pictures the engine's number formatter gets wrong, an older gap than #360 (its issue lists them)
_NUMBER_GAPS = {'#,##0.0,,"M"', "##0.0E+0", "[red]0"}


def test_as_varformat_formats():
    rows = [line.rstrip("\n").split("\t") for line in GRID.open(encoding="utf-8") if not line.startswith("#")]
    bad, refused, same = [], 0, 0
    for c, value, pic, ans in rows:
        pic, ans = json.loads(pic), json.loads(ans)
        if pic in _NUMBER_GAPS:
            continue
        got = _port("" if c == "-" else c, value, pic)
        if got is None:
            refused += 1
        elif got == ans:
            same += 1
        else:
            bad.append((c, value, pic, ans, got))
    assert not bad, bad[:10]
    assert len(rows) == 17226 and same >= 16300 and refused <= 760, (same, refused)


@pytest.mark.parametrize("picture", ["h AMPM AMPM AMPM", "h a/p AM/PM AMPM", ".dd", ",yyyy"])
def test_what_isnt_ported_is_refused(picture):
    # three designators on one hour (VarFormat: a day name, Tue PM PM PM); a separator before any date token
    # (VarFormat formats the serial, 46029.dd)
    assert V.format_date(datetime(2026, 1, 6, 13, 30, 5), picture, V.resolve("en-US")) is None


@pytest.mark.parametrize("culture", ["th-TH", "th", "de-DE_phoneb", "qps-ploc"])
def test_a_culture_not_ported_is_refused(alias, culture):
    # Thai: its dates only (the Buddhist era; its numbers are ordinary, test_thai_numbers_format)
    loc = V.resolve(culture)
    assert loc is None or V.format_date(datetime(2026, 1, 6), "Short Date", loc) is None
    got = _ask(alias, f'EVALUATE ROW("v", FORMAT(DATE(2026,1,6), "Short Date", "{culture}"))')
    assert not got.get("success") and "unsupported" in got["message"]


@pytest.mark.parametrize("culture", ["zh-CHS", "zh-CHT", " en-US", "en-US ", "en--US", "1234", "a"])
def test_a_name_locale_name_to_lcid_refuses_is_desktops_error(alias, culture):
    with pytest.raises(V.LocaleNameError):
        V.resolve(culture)
    got = _ask(alias, f'EVALUATE ROW("v", FORMAT(DATE(2026,1,6), "Short Date", "{culture}"))')
    assert not got.get("success") and got["message"].endswith("because 'The parameter is incorrect.'."), got


@pytest.mark.parametrize("dax,want", [
    # VarFormat, measured 2026-12-07 (sci-grid: th-TH and en-US alike)
    ('FORMAT(-1234.5, "Currency", "th-TH")', "-\u0e3f1,234.50"), ('FORMAT(1234.5, "#,##0.00", "th-TH")', "1,234.50"),
    ('FORMAT(1234.5, "0.00e-00", "th-TH")', "1.23e03"), ('FORMAT(1000, "0.##E+00", "en-US")', "1.E+03"),
    ('FORMAT(1234.5, "0.E+00", "en-US")', "1.E+03"), ('FORMAT(0.00012, "0.0e-0", "en-US")', "1.2e-4"),
    ('FORMAT(-1234.5, "0.00E+00;(0.00E+00)", "en-US")', "(1.23E+03)"),
    # the outside review's (VarFormat, measured 2026-12-07): past Decimal's 28 digits, escaped and quoted separators
    ('FORMAT(1E27, "Currency", "en-US")', "$1,000,000,000,000,000,000,000,000,000.00"),
    ('FORMAT(-1E30, "Currency", "en-US")', "($1,000,000,000,000,000,000,000,000,000,000.00)"),
    ('FORMAT(1E27, "Currency", "de-DE")', "1.000.000.000.000.000.000.000.000.000,00 \u20ac"),
    ('FORMAT(-1E30, "Currency", "de-DE")', "-1.000.000.000.000.000.000.000.000.000.000,00 \u20ac"),
    ('FORMAT(1.2, "0.0000000000000000000000000000E+00", "en-US")', "1.2000000000000000000000000000E+00"),
    ('FORMAT(1.2, "0.0000000000000000000000000000E+00", "de-DE")', "1,2000000000000000000000000000E+00"),
    ('FORMAT(DATE(2026,1,6), "\\.dd", "en-US")', ".06"), ('FORMAT(DATE(2026,1,6), """.""dd", "de-DE")', ".06"),
    ('FORMAT(DATE(2026,1,6), "\\,dd", "de-DE")', ",06")])
def test_thai_numbers_format_and_scientific_pictures(alias, dax, want):
    got = _ask(alias, f'EVALUATE ROW("v", {dax})')
    assert got.get("success"), got.get("message")
    assert got["data"]["tables"][0]["rows"] == [[want]]


@pytest.mark.parametrize("culture,want", [
    ("en_US", 0x409), ("sr_Latn_RS", 0x241A), ("xx_YY", 0x1000), ("i-klingon", 0x1000),
    ("xx-YY", 0x1000), ("de-XX", 0x1000), ("x-bogus", 0x1000), ("aa-ET", 0x1000), ("", 0x7F), ("de-DE", 0x407),
    ("de", 0x407), ("ja-JP", 0x411), (None, 0x409)])
def test_the_lcid_is_windows(culture, want):
    # LocaleNameToLCID's, measured on the NUC (cultures.tsv, locales.tsv)
    assert V.resolve(culture).lcid == want


def test_every_windows_culture_as_varformat():
    # the dump: GetLocaleInfoEx's strings and VarFormat's answers to probes.tsv (named formats, pictures, Currency) for
    # all 916 cultures Windows lists and the unknown names, read through the shipped data
    import importlib.util
    root = Path(__file__).parent.parent
    spec = importlib.util.spec_from_file_location("gen_vf", root / "scripts" / "gen_varformat_data.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    exp = root / "docs" / "reverse-engineering" / "experiments" / "2026-12-07-dax-format-cultures"
    probes, cult = gen.load(str(exp / "locales.tsv.gz"), str(exp / "probes.tsv"))
    bad, refused, same, errs = [], 0, 0, []
    for c, d in sorted(cult.items()):
        try:
            loc = V.resolve(c)
        except V.LocaleNameError:
            errs.append(c)
            continue
        if loc is None:
            refused += 1
            continue
        for i, (val, fmt) in enumerate(probes):
            want = d["probe"].get(i)
            if val.startswith("d:"):
                got = V.format_date(datetime.fromisoformat(val[2:]), fmt, loc)
            else:
                got = V.format_number(Decimal(val[2:]), fmt, loc)
            if got is None:
                refused += 1
            elif got == want:
                same += 1
            else:
                bad.append((c, val, fmt, want, got))
    assert not bad, bad[:10]
    # 912 cultures x 124 probes, and th-TH and th's 45 number probes; refused: their 79 date probes (the Buddhist
    # era); Desktop's error: LCID 0
    assert (len(cult), same, refused, errs) == (916, 113178, 158, ["zh-CHS", "zh-CHT"])


# Desktop 2.157's answers to what the port answered but Desktop hadn't been asked (pivot-studio
# python/tests/fixtures/dax-desktop/format-360.json, tools/oracle/dax_probes_405.py CASES_360F, 2026-12-07): dax, rows
# (or ERROR: "The locale name specified in FORMAT is not supported because 'The parameter is incorrect.'."), and why
# the port refuses where it does
DESKTOP_360F = json.loads(r"""{
 "vf_case_upper": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"EN-us\"))",
  [
   [
    "Tuesday, January 6, 2026"
   ]
  ],
  null
 ],
 "vf_underscore": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"en_US\"))",
  [
   [
    "Tuesday, January 6, 2026"
   ]
  ],
  null
 ],
 "vf_space": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \" en-US\"))",
  "ERROR",
  null
 ],
 "vf_neutral_de": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"de\"))",
  [
   [
    "Dienstag, 6. Januar 2026"
   ]
  ],
  null
 ],
 "vf_zh_chs": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\", \"zh-CHS\"))",
  "ERROR",
  null
 ],
 "vf_th_th": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Short Date\", \"th-TH\"))",
  [
   [
    "6/1/2569"
   ]
  ],
  "the Buddhist era"
 ],
 "vf_ko_medium": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Date\", \"ko-KR\"))",
  [
   [
    "26년 1월 6일"
   ]
  ],
  null
 ],
 "vf_sv_medium": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Medium Date\", \"sv-SE\"))",
  [
   [
    "06/01 2026"
   ]
  ],
  null
 ],
 "vf_hi_ampm": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h:nn AMPM\", \"gu-IN\"))",
  [
   [
    "1:30 "
   ]
  ],
  null
 ],
 "vf_w": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"w\", \"en-US\"))",
  [
   [
    "3"
   ]
  ],
  null
 ],
 "vf_ww": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,3,1), \"ww\", \"en-US\"))",
  [
   [
    "10"
   ]
  ],
  null
 ],
 "vf_q_y": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,3,1), \"q y\", \"en-US\"))",
  [
   [
    "1 60"
   ]
  ],
  null
 ],
 "vf_yyy": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"yyy\", \"en-US\"))",
  [
   [
    "266"
   ]
  ],
  null
 ],
 "vf_escaped": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"dd\\/MM/yyyy\", \"en-CA\"))",
  [
   [
    "06/01-2026"
   ]
  ],
  null
 ],
 "vf_quoted": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"dd\"\"/\"\"MM\", \"en-CA\"))",
  [
   [
    "06/01"
   ]
  ],
  null
 ],
 "vf_three_desig": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h AMPM AMPM AMPM\", \"en-US\"))",
  [
   [
    "Tue PM PM PM"
   ]
  ],
  "three designators"
 ],
 "vf_two_desig": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h AMPM AMPM\", \"en-US\"))",
  [
   [
    "13 PM PM"
   ]
  ],
  null
 ],
 "vf_lead_dot": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \".ddddd\", \"en-US\"))",
  [
   [
    "46029.ddddd"
   ]
  ],
  "a leading \".\""
 ],
 "vf_pending": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"am/pm hh h\", \"en-US\"))",
  [
   [
    "pm 01 1"
   ]
  ],
  null
 ],
 "vf_bracket": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"[h]:mm\", \"en-US\"))",
  [
   [
    ":01"
   ]
  ],
  null
 ],
 "vf_h24": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"h:mm\", \"en-US\"))",
  [
   [
    "13:30"
   ]
  ],
  null
 ],
 "vf_sci": [
  "EVALUATE ROW(\"v\", FORMAT(-1234.5, \"Scientific\", \"de-DE\"))",
  [
   [
    "-1,23E+03"
   ]
  ],
  null
 ],
 "vf_cur_ja": [
  "EVALUATE ROW(\"v\", FORMAT(-1234.5, \"Currency\", \"ja-JP\"))",
  [
   [
    "-¥1,235"
   ]
  ],
  null
 ],
 "vf_cur_fr": [
  "EVALUATE ROW(\"v\", FORMAT(-1234.5, \"Currency\", \"fr-FR\"))",
  [
   [
    "-1 234,50 €"
   ]
  ],
  null
 ],
 "vf_no_culture": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6) + TIME(13,30,5), \"Long Date\"))",
  [
   [
    "Tuesday, January 6, 2026"
   ]
  ],
  null
 ]
}""")


@pytest.mark.parametrize("name", sorted(DESKTOP_360F))
def test_as_desktop_answers_the_port_probes(alias, name):
    dax, want, refused = DESKTOP_360F[name]
    got = _ask(alias, dax)
    if refused:
        assert not got.get("success") and "unsupported" in got["message"], got
    elif want == "ERROR":
        assert not got.get("success")
        assert got["message"].endswith(
            "The locale name specified in FORMAT is not supported because 'The parameter is incorrect.'."), got
    else:
        assert got.get("success"), got.get("message")
        assert got["data"]["tables"][0]["rows"] == want


def test_the_lcid_of_a_name_is_locale_name_to_lcids():
    # names.tsv: LocaleNameToLCID on Windows 10.0.26300 (names.ps1); the port refuses (-1) only a sort suffix and
    # the pseudo-locales
    exp = Path(__file__).parent.parent / "docs" / "reverse-engineering" / "experiments" / "2026-12-07-dax-format-cultures"
    d = V._data(None)
    got = {}
    for line in (exp / "names.tsv").open(encoding="utf-8"):
        h, lcid, _err, _res = line.rstrip("\n").split("\t")
        n = bytes.fromhex(h).decode("utf-16-be")
        got[n] = (int(lcid, 16), V._lcid(n, d))
    assert len(got) == 41
    assert {n for n, (w, g) in got.items() if g != w} == {"de-DE_phoneb", "de_DE_phoneb", "qps-ploc"}
    assert all(g == -1 for n, (w, g) in got.items() if g != w)
