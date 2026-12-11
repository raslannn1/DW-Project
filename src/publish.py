"""Stage 10 - publishing (role 6): data dictionary, merged change log, row counts, manifest check."""
from __future__ import annotations

import logging

import pandas as pd

from .utils import load_stats, md_table, merge_changelogs, read_csv, verify_manifest
from .validate import reconcile

log = logging.getLogger(__name__)

FIXED = {
    "country_code": ("string", "ISO-3166 alpha-3 country code", "WHO title -> matched to WB/GHO names"),
    "population": ("int", "Total population of the country (World Bank, latest year available)", "World Bank API SP.POP.TOTL"),
    "population_year": ("int", "Year the World Bank population value refers to", "World Bank API SP.POP.TOTL"),
    "iso_year": ("int", "ISO-8601 week-year (can differ from calendar year at year ends)", "derived from publication date"),
    "iso_week": ("int", "ISO-8601 week number 1-53", "derived from publication date"),
    "week_start_utc": ("date", "Monday of the ISO week, UTC (YYYY-MM-DD)", "derived from publication date"),
    "total_reports": ("int", "distinct WHO DON reports concerning the country in the week", "WHO DON"),
    "item_ids": ("string", "pipe-separated DON article ids (lineage back to raw pages)", "WHO DON"),
    "country_name": ("string", "World Bank country name", "World Bank API"),
    "iso2": ("string", "ISO alpha-2 code", "World Bank API"),
    "region": ("string", "World Bank region", "World Bank API"),
    "income_level": ("string", "World Bank income group, or 'Not in World Bank country list'", "World Bank API"),
    "country_in_wb": ("bool", "True if the country code exists in the World Bank master", "integration"),
}


def run(cfg: dict, offline: bool = False) -> None:
    final = cfg["paths"]["final"]
    df = read_csv(final / "outbreaks_country_week.csv")
    rows = []
    for c in df.columns:
        if c in FIXED:
            t, d, s = FIXED[c]
        elif c.startswith("reports_"):
            t, d, s = "int", f"distinct reports about '{c[8:]}' in the country-week", "WHO DON"
        else:
            t, d, s = "", "", ""
            log.warning("column %s missing from data dictionary", c)
        rows.append(dict(column=c, dtype=t, description=d, source=s))
    pd.DataFrame(rows).to_csv(final / "data_dictionary.csv", index=False)
    merge_changelogs(cfg)

    rc, st = reconcile(cfg), load_stats(cfg)
    txt = ["# Row counts (paste into README section 4)", "",
           md_table(pd.DataFrame([
               ["WHO DON listing (raw articles)", rc["raw_items"]],
               ["rejected at dates (articles: outside window / invalid / future)", rc["rejected"]["dates"]],
               ["rejected at parse (articles whose title gives no country row)", rc["rejected"]["parse"]],
               ["+ rows added by splitting multi-country titles", rc["explode_extra"]],
               ["rejected at clean (country name not matched / duplicate)", rc["rejected"]["clean"]],
               ["final report-country rows", rc["final_report_country_rows"]],
               ["final country-week rows (dataset)", st.get("n_final_rows", "")],
               ["final columns", st.get("n_final_cols", "")]], columns=["item", "rows"])), "",
           f"Reconciliation: {rc['lhs']} = {rc['rhs']} -> {'OK' if rc['ok'] else 'MISMATCH'}"]
    (cfg["paths"]["reports"] / "row_counts.md").write_text("\n".join(txt), encoding="utf-8")
    bad = [x for x in verify_manifest(cfg) if x[1] != "OK"]
    if bad:
        log.error("MANIFEST PROBLEMS: %s", bad)
    log.info("publish done; manifest problems: %d", len(bad))
