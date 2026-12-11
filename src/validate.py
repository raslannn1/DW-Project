"""Stage 8 - validation (role 6): >= 8 checks, pass/fail report + row-count reconciliation."""
from __future__ import annotations

import logging

import pandas as pd

from .dates import add_iso_week, resolve_window
from .utils import md_table, read_csv

log = logging.getLogger(__name__)


def reconcile(cfg: dict) -> dict:
    i, r = cfg["paths"]["interim"], cfg["paths"]["rejected"]
    listing, parsed = read_csv(i / "listing.csv"), read_csv(i / "parsed.csv")
    rej = {s: len(read_csv(r / f"rejected_{s}.csv")) if (r / f"rejected_{s}.csv").exists() else 0
           for s in ("parse", "clean", "dates")}
    dated = read_csv(i / "cleaned.csv")
    explode_extra = len(parsed) - parsed.item_id.nunique()
    lhs = len(listing) + explode_extra
    rhs = sum(rej.values()) + len(dated)
    return dict(raw_items=len(listing), explode_extra=explode_extra, rejected=rej,
                final_report_country_rows=len(dated), lhs=lhs, rhs=rhs, ok=lhs == rhs)


def run_checks(cfg: dict):
    i, f = cfg["paths"]["interim"], cfg["paths"]["final"]
    df = read_csv(f / "outbreaks_country_week.csv")
    enr = read_csv(f / "reports_enriched.csv")
    wb = read_csv(i / "wb_countries.csv")
    wb["is_aggregate"] = wb["is_aggregate"].astype(str).str.lower().eq("true")
    gho = read_csv(i / "gho_countries.csv")
    valid = set(wb.loc[~wb.is_aggregate, "iso3"]) | set(gho["code"])
    pop = read_csv(i / "wb_population.csv")
    pop["population"] = pd.to_numeric(pop["population"], errors="coerce")
    pop["population_year"] = pd.to_numeric(pop["population_year"], errors="coerce")
    wb_codes = set(wb["iso3"])
    aggregates = set(wb.loc[wb.is_aggregate, "iso3"])
    start, end = resolve_window(cfg)
    now = pd.Timestamp.now(tz="UTC")
    ws = pd.to_datetime(df["week_start_utc"], utc=True)
    dis_cols = [c for c in df.columns if c.startswith("reports_")]
    iso = add_iso_week(ws + pd.Timedelta(days=3))        # Thursday of the week decides the ISO year

    checks = [
        ("valid_country_code", "code is a known ISO3 from WB/GHO", ~df.country_code.isin(valid)),
        ("no_regional_aggregates", "no World Bank aggregate codes", df.country_code.isin(aggregates)),
        ("iso_week_1_to_53", "week between 1 and 53", ~df.iso_week.between(1, 53)),
        ("week_start_is_monday", "week_start_utc is a Monday", ws.dt.dayofweek != 0),
        ("iso_year_week_consistent", "iso_year/iso_week match week_start_utc",
         (iso.iso_year != df.iso_year) | (iso.iso_week != df.iso_week)),
        ("no_future_dates", "week starts before now (UTC)", ws > now),
        ("inside_window", "week inside configured window", (ws < start - pd.Timedelta(days=6)) | (ws > end)),
        ("unique_country_week", "one row per country/iso_year/iso_week", df.duplicated(["country_code", "iso_year", "iso_week"])),
        ("counts_non_negative", "all report counts >= 0", df[dis_cols + ["total_reports"]].lt(0).any(axis=1)),
        ("total_equals_disease_sum", "total_reports == sum of disease columns", df[dis_cols].sum(axis=1) != df.total_reports),
        ("income_level_present", "income_level not empty", df.income_level.isna()),
        ("disease_not_null", "every report row has a disease", enr.disease.isna()),
        ("population_positive", "any population value present must be > 0",
         pop["population"].notna() & (pop["population"] <= 0)),
        ("population_year_valid", "population year present whenever a population value is present",
         pop["population"].notna() & pop["population_year"].isna()),
        ("population_unique_country", "each country appears exactly once in the population file",
         pop["iso3"].duplicated(keep=False)),
        ("population_matches_wb", "population country codes exist in the World Bank master",
         ~pop["iso3"].isin(wb_codes)),
    ]
    rows = [dict(check=n, description=d, passed=not bool(bad.any()), failing_rows=int(bad.sum()))
            for n, d, bad in checks]
    rc = reconcile(cfg)
    rows.append(dict(check="row_counts_reconcile", description="raw items + explode extra == rejected + final rows",
                     passed=rc["ok"], failing_rows=abs(rc["lhs"] - rc["rhs"])))
    return pd.DataFrame(rows), rc


def run(cfg: dict, offline: bool = False) -> None:
    res, rc = run_checks(cfg)
    res.to_csv(cfg["paths"]["reports"] / "validation_results.csv", index=False)
    txt = ["# Validation report", "", md_table(res), "",
           "## Row reconciliation", "",
           f"- raw articles: {rc['raw_items']}", f"- extra rows from splitting multi-country titles: +{rc['explode_extra']}",
           f"- rejected: {rc['rejected']}", f"- final report-country rows: {rc['final_report_country_rows']}",
           f"- {rc['lhs']} == {rc['rhs']} -> **{'OK' if rc['ok'] else 'MISMATCH'}**"]
    (cfg["paths"]["reports"] / "validation_report.md").write_text("\n".join(txt), encoding="utf-8")
    failed = res[~res.passed]
    for _, r in failed.iterrows():
        log.error("VALIDATION FAILED: %s (%d rows)", r.check, r.failing_rows)
    log.info("validation: %d/%d checks passed", int(res.passed.sum()), len(res))
