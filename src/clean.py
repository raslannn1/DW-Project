"""Stage 4 - cleaning (role 4): disease synonyms, country-name -> ISO3 (exact / exception / fuzzy),
dedup. Every fuzzy match is written to a review file; every dropped row to rejected."""
from __future__ import annotations

import logging
import re
import unicodedata

import pandas as pd
from rapidfuzz import fuzz, process

from .utils import ChangeLog, read_csv, update_stats, write_rejected

log = logging.getLogger(__name__)


def norm_name(s) -> str:
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold().replace("&", " and ")
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return re.sub(r"^the ", "", s)


# ------------------------------------------------------------ diseases
def load_disease_rules(path) -> list[tuple[str, str]]:
    df = read_csv(path)
    return list(zip(df["pattern"].str.casefold(), df["canonical"]))


def canon_disease(raw, rules) -> str | None:
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return None
    s = re.sub(r"\s+", " ", str(raw).casefold()).strip()
    for pat, canon in rules:                    # first matching rule wins -> order in the CSV matters
        if pat in s:
            return canon
    return s


# ------------------------------------------------------------ countries
def build_lookup(wb: pd.DataFrame, gho: pd.DataFrame) -> dict[str, str]:
    """normalized name -> ISO3, from World Bank (real countries only) and WHO GHO titles."""
    lookup: dict[str, str] = {}
    for name, code in zip(gho["title"], gho["code"]):
        lookup[norm_name(name)] = code
    countries = wb[~wb["is_aggregate"]]
    for name, code in zip(countries["name"], countries["iso3"]):
        key = norm_name(name)
        if key in lookup and lookup[key] != code:
            log.warning("name clash %r: GHO=%s WB=%s (keeping GHO)", key, lookup[key], code)
            continue
        lookup.setdefault(key, code)
    return lookup


def load_exceptions(path) -> dict[str, str]:
    df = read_csv(path)
    return {norm_name(n): c for n, c in zip(df["raw_name"], df["iso3"])}


def map_countries(names, lookup, exceptions, threshold: int) -> pd.DataFrame:
    keys = list(lookup)
    rows = []
    for raw in pd.unique(pd.Series(names).dropna()):
        n = norm_name(raw)
        code = method = matched = None
        score = None
        if n in exceptions:
            code, method, score = exceptions[n], "exception", 100
        elif n in lookup:
            code, method, score, matched = lookup[n], "exact", 100, n
        else:
            best = process.extractOne(n, keys, scorer=fuzz.token_sort_ratio)
            if best and best[1] >= threshold:
                matched, score = best[0], round(best[1], 1)
                code, method = lookup[matched], "fuzzy"
            else:
                method, score = "unmatched", round(best[1], 1) if best else None
                matched = best[0] if best else None
        rows.append(dict(country_raw=raw, normalized=n, country_code=code, match_method=method,
                         match_score=score, closest_name=matched))
    return pd.DataFrame(rows)


def run(cfg: dict, offline: bool = False) -> None:
    cl, interim, lk = ChangeLog(cfg, "clean"), cfg["paths"]["interim"], cfg["paths"]["lookups"]
    df = read_csv(interim / "parsed.csv")
    wb = read_csv(interim / "wb_countries.csv")
    wb["is_aggregate"] = wb["is_aggregate"].astype(str).str.lower().eq("true")
    gho = read_csv(interim / "gho_countries.csv")
    rejected = []

    # 1. disease synonyms
    rules = load_disease_rules(lk / "disease_synonyms.csv")
    df["disease"] = df["disease_raw"].map(lambda x: canon_disease(x, rules))
    changed = int((df["disease"] != df["disease_raw"].str.casefold()).sum())
    ex = df.loc[df["disease"] != df["disease_raw"].str.casefold(), ["disease_raw", "disease"]].head(1)
    cl.add("disease_synonyms", "disease", "map to canonical name via lookups/disease_synonyms.csv", changed,
           f"{ex.iloc[0, 0]} -> {ex.iloc[0, 1]}" if len(ex) else "")

    # 2. country names -> ISO3
    lookup = build_lookup(wb, gho)
    cmap = map_countries(df["country_raw"], lookup, load_exceptions(lk / "country_exceptions.csv"),
                         cfg["fuzzy_threshold"])
    review = cmap[cmap.match_method.isin(["fuzzy", "unmatched"])].sort_values("match_score")
    review.to_csv(cfg["paths"]["reports"] / "country_match_review.csv", index=False)   # REVIEW THIS BY HAND
    cmap.to_csv(interim / "country_name_map.csv", index=False)
    df = df.merge(cmap[["country_raw", "country_code", "match_method", "match_score"]],
                  on="country_raw", how="left", validate="many_to_one")
    for m, n in df.match_method.value_counts().items():
        cl.add("country_match", "country_code", f"match_method={m}", n)
    bad = df[df.country_code.isna()].assign(reject_reason="unmatched_country")
    rejected.append(bad)
    df = df[df.country_code.notna()]
    cl.add("reject_unmatched_country", "country_code", f"no match with score >= {cfg['fuzzy_threshold']}", len(bad),
           str(bad.country_raw.iloc[0]) if len(bad) else "")

    # 3. duplicates: same report + same country + same disease
    dup_mask = df.duplicated(["url", "country_code", "disease"], keep="first")
    rejected.append(df[dup_mask].assign(reject_reason="duplicate_report_country"))
    df = df[~dup_mask]
    cl.add("dedupe", "url,country_code,disease", "keep first", int(dup_mask.sum()))

    df.to_csv(interim / "cleaned.csv", index=False)
    rej = pd.concat(rejected, ignore_index=True) if rejected else pd.DataFrame()
    write_rejected(cfg, "clean", rej)
    update_stats(cfg, n_cleaned_rows=len(df), n_clean_rejected=len(rej),
                 n_fuzzy_matches=int((cmap.match_method == "fuzzy").sum()))
    cl.save()
