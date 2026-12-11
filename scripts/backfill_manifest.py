"""One-off backfill: register every active raw snapshot that is missing from MANIFEST.csv.

Sources of truth (nothing is fabricated):
  - file path + SHA256: computed from the file itself
  - row count:          parsed from the JSON content where it is embedded
  - source URL:         reconstructed from the filename + config (the URL is also the
                        one logged at retrieval time in logs/pipeline.log)
  - retrieval timestamp: the file's filesystem creation/modification time, converted
                        to UTC.  On Windows this is the moment the file was written,
                        i.e. the true retrieval time (matches logs/pipeline.log).
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.utils import (MANIFEST_COLS, _rel, load_config, sha256_file,
                       datetime, timezone)  # noqa: E402

# source URL per raw-name prefix (query params reconstructed from the filename)
def url_for(cfg: dict, name: str, file: Path) -> str:
    parts = name.split("_")
    if name.startswith("who_don_pager_"):
        skip = parts[3]
        return (f"https://www.who.int/api/emergencies/diseaseoutbreaknews?sf_culture=en"
                f"&%24orderby=PublicationDateAndTime+desc"
                f"&%24select=Title%2CUrlName%2CPublicationDateAndTime&%24top=40"
                f"&%24skip={skip}&%24count=true")
    if name.startswith("who_don_api_"):
        skip = parts[3]
        return (f"https://www.who.int/api/news/diseaseoutbreaknews?sf_culture=en"
                f"&%24orderby=PublicationDateAndTime+desc"
                f"&%24select=Title%2CUrlName%2CPublicationDateAndTime&%24top=100"
                f"&%24skip={skip}")
    if name.startswith("wb_pop_p"):
        page = name.removeprefix("wb_pop_p")
        return (f"https://api.worldbank.org/v2/country/indicator/SP.POP.TOTL"
                f"?format=json&per_page=100&page={page}")
    if name.startswith("wb_countries_p"):
        page = name.removeprefix("wb_countries_p")
        return f"https://api.worldbank.org/v2/country?format=json&per_page=100&page={page}"
    if name == "gho_country_dimension":
        return "https://ghoapi.azureedge.net/api/DIMENSION/COUNTRY/DimensionValues"
    if name.startswith("gho_indicator_"):
        year = parts[2]
        return (f"https://ghoapi.azureedge.net/api/MORT_100"
                f"?%24filter=TimeDim+eq+{year}"
                f"&%24select=SpatialDim%2CTimeDim%2CNumericValue%2CValue%2CDim1%2CDim2%2CDim3")
    return ""


def raw_name(path: Path) -> str:
    """Snapshot name WITHOUT the date suffix (the name fetch_json was called with)."""
    if path.suffix == ".json":
        stem = path.name[:-5]
        # date suffix is exactly 8 digits: <name>_<YYYYMMDD>
        return stem[:-9] if len(stem) > 9 and stem[-9] == "_" and stem[-8:].isdigit() else stem
    return path.stem


def rows_for(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if isinstance(data, list):
        return len(data[1]) if len(data) == 2 and isinstance(data[1], list) else len(data)
    if isinstance(data, dict) and isinstance(data.get("value"), list):
        return len(data["value"])
    return None


def notes_for(cfg: dict, name: str) -> str:
    if name.startswith("who_don_pager_"):
        return "WHO DON pager JSON (backfilled: file predates manifest fix)"
    if name.startswith("who_don_api_"):
        return "WHO DON legacy API JSON fallback (backfilled)"
    if name.startswith("wb_pop_p"):
        return "World Bank SP.POP.TOTL JSON (backfilled)"
    if name.startswith("wb_countries_p"):
        return "World Bank country API JSON (backfilled)"
    if name == "gho_country_dimension":
        return "WHO GHO country dimension JSON (backfilled)"
    if name.startswith("gho_indicator_"):
        return "WHO GHO MORT_100 indicator JSON (backfilled)"
    return "backfilled raw snapshot"


def mtime_utc(path: Path) -> str:
    """True retrieval time: the moment the file was written (UTC, ISO-8601)."""
    ts = path.stat().st_mtime
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds")


def main() -> int:
    cfg = load_config("config.yaml")
    raw = cfg["paths"]["raw"]
    mp = raw / "MANIFEST.csv"
    known: dict[str, set] = {}
    if mp.exists():
        for r in csv.DictReader(mp.open(encoding="utf-8")):
            known.setdefault(r["file"], set()).add(r["sha256"])

    rows = []
    for path in sorted(raw.rglob("*")):
        if not path.is_file() or path.name == "MANIFEST.csv":
            continue
        rel = _rel(cfg, path)
        sha = sha256_file(path)
        if rel in known and sha in known[rel]:
            continue                                    # already registered, hash matches
        name = raw_name(path)
        rows.append([rel, url_for(cfg, name, path), mtime_utc(path), sha,
                     rows_for(path) if path.suffix == ".json" else "",
                     notes_for(cfg, name)])

    if rows:
        new = not mp.exists()
        with mp.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(MANIFEST_COLS)
            w.writerows(rows)
    print(f"backfilled {len(rows)} manifest entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
