"""Stage 7 - integration (role 2). Regional aggregates are removed FIRST, then a many_to_one merge
with indicator=True; row counts before/after are proven."""
from __future__ import annotations

import json
import logging

import pandas as pd

from .utils import ChangeLog, md_table, read_csv, update_stats

log = logging.getLogger(__name__)
NOT_IN_WB = "Not in World Bank country list"


def load_master(cfg: dict):
    wb = read_csv(cfg["paths"]["interim"] / "wb_countries.csv")
    wb["is_aggregate"] = wb["is_aggregate"].astype(str).str.lower().eq("true")
    pop = read_csv(cfg["paths"]["interim"] / "wb_population.csv")
    master = (wb[~wb.is_aggregate][["iso3", "name", "iso2", "region", "income_level"]]
              .rename(columns={"iso3": "country_code", "name": "country_name"})
              .merge(pop[["iso3", "population", "population_year"]], left_on="country_code",
                     right_on="iso3", how="left")
              .drop(columns="iso3"))
    # Leave population NaN for countries not in the World Bank master (e.g. GUF, MYT, REU);
    # do not invent a zero population for them.
    master["population"] = pd.to_numeric(master["population"], errors="coerce").astype("Int64")
    master["population_year"] = pd.to_numeric(master["population_year"], errors="coerce").astype("Int64")
    return master, int(wb.is_aggregate.sum())


def finalize_population(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure population columns are Int64. Countries not in the World Bank master keep NaN
    (we do not invent a zero population for them)."""
    for col in ("population", "population_year"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")
    return df


def enrich(df: pd.DataFrame, master: pd.DataFrame):
    before = len(df)
    m = df.merge(master, on="country_code", how="left", validate="many_to_one", indicator=True)
    assert len(m) == before, "many_to_one merge must not change the row count"
    counts = m["_merge"].value_counts()
    both, left_only = int(counts.get("both", 0)), int(counts.get("left_only", 0))
    m["country_in_wb"] = m["_merge"].eq("both")
    m["income_level"] = m["income_level"].fillna(NOT_IN_WB)
    return m.drop(columns="_merge"), both, left_only


def run(cfg: dict, offline: bool = False) -> None:
    cl, interim, final = ChangeLog(cfg, "integrate"), cfg["paths"]["interim"], cfg["paths"]["final"]
    master, n_agg = load_master(cfg)
    cl.add("drop_regional_aggregates", "region", "remove World Bank rows with region 'Aggregates' BEFORE merging", n_agg)
    wide = read_csv(interim / "weekly_wide.csv")
    dated = read_csv(interim / "cleaned.csv")

    final_df, both, left_only = enrich(wide, master)
    right_only = int((~master.country_code.isin(wide.country_code)).sum())
    enriched, r_both, r_left = enrich(dated, master)
    final_df = finalize_population(final_df)
    final_df.to_csv(final / "outbreaks_country_week.csv", index=False)
    enriched.to_csv(final / "reports_enriched.csv", index=False)

    unmatched = sorted(final_df.loc[~final_df.country_in_wb, "country_code"].unique())
    stats = dict(merge_both=both, merge_left_only=left_only, merge_right_only=right_only,
                 rows_before=len(wide), rows_after=len(final_df))
    (interim / "integration_stats.json").write_text(json.dumps(stats, indent=1))
    update_stats(cfg, n_final_rows=len(final_df), n_final_cols=final_df.shape[1])
    cl.add("merge_country_attributes", "country_code", "left join weekly table to WB master, many_to_one",
           left_only, f"{left_only} weekly rows have no World Bank country (income set to '{NOT_IN_WB}')")

    rep = ["# Integration report", "",
           "## Main merge: weekly table <- World Bank country master", "",
           "- Key: `country_code` (ISO3). Left side: many rows per country (one per week). Right side: one row per country.",
           "- Cardinality enforced with `validate='many_to_one'` (pandas raises if the master has a duplicated key).",
           f"- Regional aggregates removed before merging: **{n_agg}** (e.g. 'Arab World', 'World').",
           f"- Rows before: **{len(wide)}**, rows after: **{len(final_df)}** (must be equal).", "",
           md_table(pd.DataFrame({"merge outcome": ["both (matched)", "left_only (reports, no WB country)",
                                                    "right_only (WB countries with no reports)"],
                                  "count": [both, left_only, right_only]})), "",
           "## Secondary merge: report-level rows <- master", "",
           f"- rows before {len(dated)}, after {len(enriched)}, matched {r_both}, left_only {r_left}.", "",
           "## Country codes that did not match the World Bank master", "",
           ", ".join(unmatched) if unmatched else "None."]
    (cfg["paths"]["reports"] / "integration_report.md").write_text("\n".join(rep), encoding="utf-8")
    cl.save()
