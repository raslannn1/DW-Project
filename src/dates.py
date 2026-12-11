"""Stage 2 - dates (role 5): explicit formats -> UTC, ISO week; invalid / future / out-of-window ARTICLES -> rejected.
(STAGE_ORDER: ingest -> dates -> parse -> profile -> clean -> transform -> integrate -> validate -> figures -> publish)
Runs before title splitting so every later stage (and every reject reason) only concerns articles inside the window."""
from __future__ import annotations

import logging

import pandas as pd

from .utils import ChangeLog, read_csv, update_stats, write_rejected

log = logging.getLogger(__name__)


def parse_dates(series: pd.Series, formats: list[str]) -> pd.Series:
    """Try each EXPLICIT format in order; values no format can read stay NaT."""
    out = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns, UTC]")
    for fmt in formats:
        out = out.fillna(pd.to_datetime(series, format=fmt, errors="coerce", utc=True))
    return out


def add_iso_week(ts: pd.Series) -> pd.DataFrame:
    """Use ISO year with ISO week: 2024-12-30 is week 1 of ISO year 2025."""
    iso = ts.dt.isocalendar()
    week_start = ts.dt.normalize() - pd.to_timedelta(ts.dt.dayofweek, unit="D")
    return pd.DataFrame({"iso_year": iso["year"].astype("Int64"), "iso_week": iso["week"].astype("Int64"),
                         "week_start_utc": week_start.dt.strftime("%Y-%m-%d")}, index=ts.index)


def resolve_window(cfg: dict):
    w = cfg["window"]
    start = pd.Timestamp(w["start"], tz="UTC")
    end = pd.Timestamp.now(tz="UTC") if str(w["end"]).lower() == "today" else pd.Timestamp(w["end"], tz="UTC")
    return start, end


def run(cfg: dict, offline: bool = False) -> None:
    cl, interim = ChangeLog(cfg, "dates"), cfg["paths"]["interim"]
    df = read_csv(interim / "listing.csv")        # one row per ARTICLE, before title splitting
    rejected = []
    df["pub_date"] = parse_dates(df["date_raw"], cfg["date_formats"])
    bad = df[df.pub_date.isna()].assign(reject_reason="invalid_date")
    for v in bad.date_raw.dropna().unique()[:5]:
        log.warning("unparseable date: %r", v)
    rejected.append(bad)
    df = df[df.pub_date.notna()].copy()
    cl.add("parse_dates", "pub_date", f"formats {cfg['date_formats']} -> UTC", len(df),
           f"{bad.date_raw.iloc[0]!r} unparseable" if len(bad) else "all parsed")
    cl.add("reject_invalid_date", "pub_date", "no explicit format matched", len(bad))

    start, end = resolve_window(cfg)
    now = pd.Timestamp.now(tz="UTC")
    fut = df.pub_date > now
    rejected.append(df[fut].assign(reject_reason="future_date"))
    df = df[~fut]
    out = (df.pub_date < start) | (df.pub_date > end)
    rejected.append(df[out].assign(reject_reason="out_of_window"))
    df = df[~out].copy()
    cl.add("reject_future", "pub_date", "date after now (UTC)", int(fut.sum()))
    cl.add("reject_out_of_window", "pub_date", f"outside {start.date()}..{end.date()}", int(out.sum()))

    df = pd.concat([df, add_iso_week(df["pub_date"])], axis=1)
    df["pub_date"] = df["pub_date"].dt.strftime("%Y-%m-%dT%H:%M:%S+00:00")
    df.to_csv(interim / "listing_dated.csv", index=False)
    rej = pd.concat(rejected, ignore_index=True)
    rej["pub_date"] = rej["pub_date"].astype(str)
    write_rejected(cfg, "dates", rej)
    update_stats(cfg, n_articles_in_window=len(df), n_dates_rejected=len(rej))
    cl.save()
