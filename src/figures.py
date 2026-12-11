"""Stage 9 - six pandas figures (role 5). All numbers come from the pipeline's files."""
from __future__ import annotations

import json
import logging

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from .dates import add_iso_week, parse_dates, resolve_window
from .utils import read_csv

log = logging.getLogger(__name__)


def _save(ax, cfg, name, title, xlabel, ylabel):
    ax.set_title(title)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.figure.tight_layout()
    ax.figure.savefig(cfg["paths"]["figures"] / name, dpi=150)
    plt.close(ax.figure)


def weekly_counts(df: pd.DataFrame, week_col="week_start_utc") -> pd.Series:
    s = pd.to_datetime(df.drop_duplicates("url")[week_col], utc=True).dt.tz_localize(None)
    if s.empty:
        return pd.Series(dtype="int64")
    c = s.value_counts().sort_index()
    return c.reindex(pd.date_range(c.index.min(), c.index.max(), freq="7D"), fill_value=0)


def run(cfg: dict, offline: bool = False) -> None:
    i, f = cfg["paths"]["interim"], cfg["paths"]["final"]
    listing, parsed = read_csv(i / "listing.csv"), read_csv(i / "parsed.csv")
    enr = read_csv(f / "reports_enriched.csv")
    stats = json.loads((i / "integration_stats.json").read_text())
    notes = ["# Visualization notes", "", "_Draft findings are computed from the data; edit them with your interpretation._", ""]

    # 1 reports per week (line)
    wk = weekly_counts(enr)
    if wk.empty:
        raise RuntimeError("no enriched rows in the window - figures need reports_enriched.csv rows")
    ax = wk.plot(kind="line", figsize=(10, 4))
    _save(ax, cfg, "01_reports_per_week.png", "Outbreak reports per ISO week", "Week start (UTC)", "Distinct reports")
    notes += ["## 01 Reports per week", f"Peak week starts {wk.idxmax().date()} with {int(wk.max())} reports; "
              f"median week has {wk.median():.0f}; {int((wk == 0).sum())} weeks have none.", ""]

    # 2 top 10 diseases (barh)
    top = enr.drop_duplicates(["url", "disease"]).groupby("disease")["url"].nunique().nlargest(10).sort_values()
    ax = top.plot(kind="barh", figsize=(8, 5))
    _save(ax, cfg, "02_top10_diseases.png", "Top 10 diseases by number of reports", "Distinct reports", "Disease")
    notes += ["## 02 Top 10 diseases", f"'{top.index[-1]}' leads with {int(top.iloc[-1])} reports "
              "(counted as reports, not countries: a multi-country report counts once).", ""]

    # 3 reports by income group (bar)
    inc = enr.groupby("income_level")["url"].nunique().sort_values(ascending=False)
    ax = inc.plot(kind="bar", figsize=(8, 5), rot=30)
    _save(ax, cfg, "03_reports_by_income.png", "Reports by country income group", "World Bank income group", "Distinct reports")
    notes += ["## 03 Reports by income group", f"'{inc.index[0]}' has the most reports ({int(inc.iloc[0])}). "
              "A report naming countries from two groups counts in both.", ""]

    # 4 missing values before / after (barh)
    # BEFORE = every row at country level after cleaning (accepted + rejected).
    # AFTER = the enriched final rows (also at country level).
    # Both use consistent observational unit: country-rows.
    rej_clean_p = cfg["paths"]["rejected"] / "rejected_clean.csv"
    cleaned_p = cfg["paths"]["interim"] / "cleaned.csv"
    if rej_clean_p.exists() and cleaned_p.exists():
        cleaned_df = read_csv(cleaned_p)
        rejected_clean = read_csv(rej_clean_p).drop(columns=["reject_reason", "reject_stage"], errors="ignore")
        before = pd.concat([cleaned_df, rejected_clean], ignore_index=True)
    else:
        # Fallback: use parsed+rejected_parse (not ideal, but backward compatible)
        rej_p = cfg["paths"]["rejected"] / "rejected_parse.csv"
        before = pd.concat([parsed, read_csv(rej_p).drop(columns=["reject_reason", "reject_stage"], errors="ignore")],
                           ignore_index=True) if rej_p.exists() else parsed
    miss = pd.DataFrame({"before cleaning": before.isna().mean() * 100, "after cleaning": enr.isna().mean() * 100})
    n_all = len(miss)
    shown = miss[miss.max(axis=1) > 0]
    shown = (shown if len(shown) else miss).assign(_m=lambda d: d.max(axis=1)).sort_values("_m").drop(columns="_m")
    ax = shown.plot(kind="barh", figsize=(9, max(3.5, 0.55 * len(shown) + 2)))
    _save(ax, cfg, "04_missing_before_after.png", "Missing values per column, before vs after cleaning",
          f"Missing (%)  -  {n_all - len(shown)} of {n_all} columns with no missing values omitted", "Column")
    worst = shown.max(axis=1).idxmax()
    notes += ["## 04 Missing values", f"Before cleaning '{worst}' is missing in {shown.loc[worst].max():.1f}% of rows "
              f"at country-row level. After cleaning those rows are rejected; the only gaps left are "
              f"{', '.join(c for c in shown.index if shown.loc[c, 'after cleaning'] > 0)} for countries the World Bank does not list.", ""]

    # 5 main numeric column before / after: reports per week, SAME period (the configured window) for both
    start, end = resolve_window(cfg)
    bd = parse_dates(listing["date_raw"], cfg["date_formats"]).dropna()
    bd = bd[(bd >= start) & (bd <= end)]
    b = listing.loc[bd.index].assign(week_start_utc=add_iso_week(bd)["week_start_utc"])
    s0 = start.tz_localize(None).normalize()
    s0 = s0 - pd.Timedelta(days=s0.dayofweek)
    wb_, wa_ = weekly_counts(b), wk
    idx = pd.date_range(s0, max(wb_.index.max(), wa_.index.max()), freq="7D")
    both = pd.DataFrame({"before cleaning": wb_.reindex(idx, fill_value=0), "after cleaning": wa_.reindex(idx, fill_value=0)})
    ax = both.plot(kind="hist", bins=np.arange(-0.5, both.values.max() + 1.5, 1), alpha=0.6, figsize=(8, 4.5))
    _save(ax, cfg, "05_reports_per_week_distribution.png",
          f"Reports per week: before vs after cleaning ({start.date()} to {end.date()})",
          "Distinct reports in a week", "Number of weeks")
    notes += ["## 05 Reports per week, before vs after", f"Over the same {len(idx)} weeks the mean is "
              f"{both['before cleaning'].mean():.2f} reports per week before cleaning and {both['after cleaning'].mean():.2f} after; "
              f"{int((both['before cleaning'] == 0).sum())} weeks are empty before and {int((both['after cleaning'] == 0).sum())} after. "
              "The gap is reports removed by cleaning (no country in the title, unmatched names, regions).", ""]

    # 6 merge outcome (bar)
    m = pd.Series({"weekly rows matched\nto a WB country": stats["merge_both"],
                   "weekly rows with\nno WB country": stats["merge_left_only"],
                   "WB countries with\nno reports": stats["merge_right_only"]}).sort_values(ascending=False)
    ax = m.plot(kind="bar", figsize=(7, 4.5), rot=15)
    _save(ax, cfg, "06_merge_outcome.png", "Main merge: matched rows vs rows found in one source only", "Merge outcome (left table = weekly rows, right table = WB countries)", "Rows in that table")
    notes += ["## 06 Merge outcome", f"{stats['merge_both']} weekly rows matched a World Bank country; "
              f"{stats['merge_left_only']} did not; {stats['merge_right_only']} countries never appear in the reports.", ""]

    text = "\n".join(notes)
    rep = cfg["paths"]["reports"]
    (rep / "visualization_notes.md").write_text(text, encoding="utf-8")
    log.info("6 figures saved; visualization_notes.md written")
