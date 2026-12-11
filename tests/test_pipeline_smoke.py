"""End-to-end on tiny synthetic data (no network): parse -> ... -> publish."""
import json, shutil
from pathlib import Path
import pandas as pd
from src.utils import load_config, setup_logging, read_csv
from src.pipeline import run_stages
from src.validate import run_checks

ROOT = Path(__file__).resolve().parent.parent

def make_cfg(tmp):
    shutil.copy(ROOT / "config.yaml", tmp / "config.yaml")
    shutil.copytree(ROOT / "lookups", tmp / "lookups")
    cfg = load_config(tmp / "config.yaml")
    setup_logging(cfg)
    return cfg

def test_end_to_end(tmp_path):
    cfg = make_cfg(tmp_path)
    i = cfg["paths"]["interim"]
    pd.DataFrame([
        ["Cholera – Sudan", "https://x/disease-outbreak-news/item/2024-DON1", "15 January 2024"],
        ["Cholera – Sudan", "https://x/disease-outbreak-news/item/2024-DON2", "22 January 2024"],
        ["Mpox – Uganda and Kenya", "https://x/disease-outbreak-news/item/2024-DON3", "30 December 2024"],
        ["Measles - Egypt", "https://x/disease-outbreak-news/item/2024-DON4", "2024-03-05T00:00:00Z"],
        ["Monkeypox - Wakanda", "https://x/disease-outbreak-news/item/2024-DON5", "1 February 2024"],
        ["Dengue - Brazil", "https://x/disease-outbreak-news/item/2024-DON6", "not a date"],
        ["Cholera – Global situation", "https://x/disease-outbreak-news/item/2024-DON7", "1 March 2024"],
        ["Avian Influenza A(H5N1) - Cambodia", "https://x/disease-outbreak-news/item/2024-DON8", "1 March 2019"],
        ["Cholera - Arab World", "https://x/disease-outbreak-news/item/2024-DON9", "1 April 2024"],
    ], columns=["title", "url", "date_raw"]).assign(source_page="p1").to_csv(i / "listing.csv", index=False)
    pd.DataFrame([
        ["SDN", "SD", "Sudan", "Sub-Saharan Africa", "Low income", False],
        ["UGA", "UG", "Uganda", "Sub-Saharan Africa", "Low income", False],
        ["KEN", "KE", "Kenya", "Sub-Saharan Africa", "Lower middle income", False],
        ["EGY", "EG", "Egypt, Arab Rep.", "Middle East & North Africa", "Lower middle income", False],
        ["BRA", "BR", "Brazil", "Latin America & Caribbean", "Upper middle income", False],
        ["KHM", "KH", "Cambodia", "East Asia & Pacific", "Lower middle income", False],
        ["ARB", "1A", "Arab World", "Aggregates", "Aggregates", True],
    ], columns=["iso3", "iso2", "name", "region", "income_level", "is_aggregate"]).to_csv(i / "wb_countries.csv", index=False)
    pd.DataFrame({"code": ["SDN", "UGA", "KEN", "EGY", "BRA", "KHM", "TKL"],
                  "title": ["Sudan", "Uganda", "Kenya", "Egypt", "Brazil", "Cambodia", "Tokelau"],
                  "region_code": "X", "region_title": "X"}).to_csv(i / "gho_countries.csv", index=False)
    pd.DataFrame([["SDN", 2023, 48000000], ["UGA", 2023, 47000000], ["KEN", 2023, 54000000],
                  ["EGY", 2023, 102000000], ["BRA", 2023, 215000000], ["KHM", 2023, 16700000]],
                 columns=["iso3", "population_year", "population"]).to_csv(i / "wb_population.csv", index=False)
    # gho_indicator.csv - needed by profile stage
    pd.DataFrame(columns=["year", "country_code", "numeric_value", "value", "dim1", "dim2", "dim3"]).to_csv(i / "gho_indicator.csv", index=False)

    run_stages(cfg, ["parse", "clean", "dates", "transform", "integrate", "profile", "validate", "figures", "publish"], True)
    final = read_csv(cfg["paths"]["final"] / "outbreaks_country_week.csv")
    # DON3 names two countries -> two rows; 30 Dec 2024 belongs to ISO week 1 of 2025
    uga = final[final.country_code == "UGA"].iloc[0]
    assert (uga.iso_year, uga.iso_week, uga.reports_mpox) == (2025, 1, 1)
    assert set(final.country_code) == {"SDN", "UGA", "KEN", "EGY"}      # Wakanda/Arab World/invalid/old rejected
    assert final[final.country_code == "SDN"].total_reports.sum() == 2
    res, rc = run_checks(cfg)
    assert res.passed.all(), res[~res.passed]
    assert rc["ok"]

    # Population validation: every WB country present must have population > 0,
    # a population_year whenever population is present, appear exactly once, and
    # match a World Bank master code.
    pop = read_csv(i / "wb_population.csv")
    wb = read_csv(i / "wb_countries.csv")
    assert (pop["population"] > 0).all(), pop[pop["population"] <= 0]
    assert pop.loc[pop["population"].notna(), "population_year"].notna().all()
    assert pop["iso3"].is_unique
    assert set(pop["iso3"]).issubset(set(wb["iso3"]))
    for n in ["01_reports_per_week", "02_top10_diseases", "03_reports_by_income", "04_missing_before_after",
              "05_reports_per_week_distribution", "06_merge_outcome"]:
        assert (cfg["paths"]["figures"] / f"{n}.png").exists()
    reasons = set()
    for s in ("parse", "clean", "dates"):
        reasons |= set(read_csv(cfg["paths"]["rejected"] / f"rejected_{s}.csv").reject_reason)
    assert {"non_country", "unmatched_country", "invalid_date", "out_of_window"} <= reasons
    assert (cfg["paths"]["final"] / "data_dictionary.csv").exists()
