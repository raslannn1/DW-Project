import pandas as pd
from src.dates import parse_dates, add_iso_week

FORMATS = ["%d %B %Y", "ISO8601"]

def test_two_formats_and_invalid():
    s = pd.Series(["15 January 2024", "2024-02-03T10:00:00Z", "garbage", None])
    out = parse_dates(s, FORMATS)
    assert out.iloc[0] == pd.Timestamp("2024-01-15", tz="UTC")
    assert out.iloc[1] == pd.Timestamp("2024-02-03 10:00", tz="UTC")
    assert out.iloc[2:].isna().all()

def test_iso_week_year_boundary():
    ts = parse_dates(pd.Series(["30 December 2024", "1 January 2021", "6 January 2025"]), FORMATS)
    w = add_iso_week(ts)
    assert (w.iso_year[0], w.iso_week[0]) == (2025, 1)      # 30 Dec 2024 is week 1 of 2025
    assert (w.iso_year[1], w.iso_week[1]) == (2020, 53)     # 1 Jan 2021 is week 53 of 2020
    assert w.week_start_utc[0] == "2024-12-30" and w.week_start_utc[2] == "2025-01-06"
