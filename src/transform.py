"""Stage 6 - transformation (role 5): country x ISO-week table, one column per focus disease.
DECISION: a count is the number of DISTINCT REPORTS (articles) concerning that country in that week.
A report naming 3 countries counts once in each country's row but only once in global totals."""
from __future__ import annotations

import logging

import pandas as pd

from .utils import ChangeLog, read_csv, update_stats

log = logging.getLogger(__name__)
KEY = ["country_code", "iso_year", "iso_week", "week_start_utc"]


def build_weekly(df: pd.DataFrame, focus: list[str]):
    df = df.copy()
    df["disease_group"] = df["disease"].where(df["disease"].isin(focus), "other")
    long = (df.groupby(KEY + ["disease"]).agg(n_reports=("url", "nunique")).reset_index())
    wide = (df.groupby(KEY + ["disease_group"])["url"].nunique().unstack("disease_group", fill_value=0))
    for c in focus + ["other"]:
        if c not in wide.columns:
            wide[c] = 0
    wide = wide[focus + ["other"]].add_prefix("reports_").reset_index()
    tot = df.groupby(KEY).agg(total_reports=("url", "nunique"),
                              item_ids=("item_id", lambda s: "|".join(sorted(set(s))))).reset_index()
    wide = wide.merge(tot, on=KEY, validate="one_to_one")
    return long, wide.sort_values(KEY).reset_index(drop=True)


def run(cfg: dict, offline: bool = False) -> None:
    cl, interim = ChangeLog(cfg, "transform"), cfg["paths"]["interim"]
    df = read_csv(interim / "cleaned.csv")
    long, wide = build_weekly(df, cfg["diseases_focus"])
    cl.add("aggregate_country_week", "n_reports", "distinct reports per country/ISO week/disease",
           len(df) - len(long), f"{len(df)} report-country rows -> {len(long)} country-week-disease rows")
    cl.add("pivot_wide", "disease", f"one column per focus disease {cfg['diseases_focus']} + other", len(wide))
    long.to_csv(interim / "weekly_long.csv", index=False)
    wide.to_csv(interim / "weekly_wide.csv", index=False)
    update_stats(cfg, n_weekly_long=len(long), n_weekly_wide=len(wide))
    cl.save()
