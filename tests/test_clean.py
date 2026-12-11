import pandas as pd
from src.clean import norm_name, build_lookup, map_countries, canon_disease, load_disease_rules

def test_norm_name():
    assert norm_name("Côte d'Ivoire") == "cote d ivoire"
    assert norm_name("The Gambia") == "gambia"
    assert norm_name("Türkiye") == "turkiye"

def _lookup():
    wb = pd.DataFrame({"iso3": ["NGA", "NER", "EGY"], "name": ["Nigeria", "Niger", "Egypt, Arab Rep."],
                       "is_aggregate": [False, False, False]})
    gho = pd.DataFrame({"code": ["NGA"], "title": ["Nigeria"]})
    return build_lookup(wb, gho)

def test_exact_exception_fuzzy_unmatched():
    lk = _lookup()
    m = map_countries(["Nigeria", "Egypt", "Nigeriaa", "Atlantis"], lk, {"egypt": "EGY"}, 90).set_index("country_raw")
    assert m.loc["Nigeria", "match_method"] == "exact"
    assert m.loc["Egypt", "match_method"] == "exception"
    assert m.loc["Nigeriaa", "match_method"] == "fuzzy" and m.loc["Nigeriaa", "country_code"] == "NGA"
    assert m.loc["Atlantis", "match_method"] == "unmatched"

def test_threshold_blocks_niger_vs_nigeria():
    wb = pd.DataFrame({"iso3": ["NGA"], "name": ["Nigeria"], "is_aggregate": [False]})
    lk = build_lookup(wb, pd.DataFrame({"code": [], "title": []}))
    assert map_countries(["Niger"], lk, {}, 90).iloc[0].match_method == "unmatched"

def test_aggregates_excluded_from_lookup():
    wb = pd.DataFrame({"iso3": ["ARB"], "name": ["Arab World"], "is_aggregate": [True]})
    assert build_lookup(wb, pd.DataFrame({"code": [], "title": []})) == {}

def test_disease_synonyms(tmp_path):
    p = tmp_path / "d.csv"
    p.write_text("pattern,canonical\nmonkeypox,mpox\nmpox,mpox\ncholera,cholera\n")
    rules = load_disease_rules(p)
    assert canon_disease("Monkeypox", rules) == "mpox"
    assert canon_disease("Cholera ", rules) == "cholera"
    assert canon_disease("Legionellosis", rules) == "legionellosis"


def test_real_exceptions_file():
    from pathlib import Path
    from src.clean import load_exceptions
    ex = load_exceptions(Path(__file__).resolve().parent.parent / "lookups" / "country_exceptions.csv")
    assert ex[norm_name("The Republic of Rwanda")] == "RWA"
    assert ex[norm_name("Republic of South Sudan")] == "SSD"
    assert ex[norm_name("La Réunion")] == "REU"
