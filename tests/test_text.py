import pytest
from src.text import parse_title, clean_title

@pytest.mark.parametrize("title,disease,places,status", [
    ("Cholera – Sudan", "Cholera", ["Sudan"], "ok"),
    ("Cholera - Sudan", "Cholera", ["Sudan"], "ok"),
    ("Cholera — Sudan", "Cholera", ["Sudan"], "ok"),
    ("Measles - Chad and Nigeria", "Measles", ["Chad", "Nigeria"], "ok"),
    ("Dengue – Brazil, Peru; Colombia", "Dengue", ["Brazil", "Peru", "Colombia"], "ok"),
    ("Cholera - Trinidad and Tobago", "Cholera", ["Trinidad and Tobago"], "ok"),
    ("Avian Influenza A(H5N1) – Cambodia (Update)", "Avian Influenza A(H5N1)", ["Cambodia"], "ok"),
    ("Disease Outbreak News; Mpox - Uganda", "Mpox", ["Uganda"], "ok"),
    ("Cholera – South Africa", "Cholera", ["South Africa"], "ok"),
    ("Ebola disease caused by Bundibugyo virus- Democratic Republic of the Congo, Kenya and Nigeria",
     "Ebola disease caused by Bundibugyo virus", ["Democratic Republic of the Congo", "Kenya", "Nigeria"], "ok"),
    ("Circulating vaccine-derived poliovirus type 1 – Syrian Arab Republic",
     "Circulating vaccine-derived poliovirus type 1", ["Syrian Arab Republic"], "ok"),
    ("Influenza A(H5N1) - United States of America", "Influenza A(H5N1)", ["United States of America"], "ok"),
    # newer WHO style: comma instead of dash
    ("Ebola disease caused by Bundibugyo virus, Democratic Republic of the Congo, Kenya and Nigeria",
     "Ebola disease caused by Bundibugyo virus", ["Democratic Republic of the Congo", "Kenya", "Nigeria"], "ok"),
    ("Ebola disease caused by Bundibugyo virus, Democratic Republic of the Congo & Uganda",
     "Ebola disease caused by Bundibugyo virus", ["Democratic Republic of the Congo", "Uganda"], "ok"),
    ("Mpox – São Tomé and Príncipe", "Mpox", ["São Tomé and Príncipe"], "ok"),
    ("Mpox - United Kingdom of Great Britain and Northern Ireland", "Mpox", ["United Kingdom of Great Britain and Northern Ireland"], "ok"),
    ("Mpox - United Kingdom of Great Britain and Northern Ireland ex Nigeria", "Mpox", ["United Kingdom of Great Britain and Northern Ireland"], "ok"),
    ("Mpox - Japan (ex-China)", "Mpox", ["Japan"], "ok"),
    ("Cholera - Mexico", "Cholera", ["Mexico"], "ok"),
    # "Multi-country" inside a longer disease phrase, but a real country after the dash: keep it
    ("Multi-country outbreak of Salmonella Typhimurium linked to chocolate products \u2013 Europe and the United States of America",
     "Multi-country outbreak of Salmonella Typhimurium linked to chocolate products", ["the United States of America"], "ok"),
    # tight hyphen "Disease-Country" (real titles)
    ("Diphtheria-Guinea", "Diphtheria", ["Guinea"], "ok"),
    ("Measles-Indonesia", "Measles", ["Indonesia"], "ok"),
    ("Middle East respiratory syndrome coronavirus-Kingdom of Saudi Arabia",
     "Middle East respiratory syndrome coronavirus", ["Kingdom of Saudi Arabia"], "ok"),
    ("Circulating vaccine-derived poliovirus type 2 (cVDPV2)-Indonesia",
     "Circulating vaccine-derived poliovirus type 2 (cVDPV2)", ["Indonesia"], "ok"),
    ("Human infection caused by avian Influenza A(H5N2)-Mexico",
     "Human infection caused by avian Influenza A(H5N2)", ["Mexico"], "ok"),
    ("Influenza A (H1N2) variant virus-United States of America",
     "Influenza A (H1N2) variant virus", ["United States of America"], "ok"),
    # a one-sided hyphen followed by a lowercase word is NOT a separator
    ("SARS-CoV-2 mink- associated variant strain \u2013 Denmark",
     "SARS-CoV-2 mink- associated variant strain", ["Denmark"], "ok"),
    ("Human infection with avian influenza A(H5N1) \uff70 Cambodia",
     "Human infection with avian influenza A(H5N1)", ["Cambodia"], "ok"),
    ("Cholera \u2013 Sudan", "Cholera", ["Sudan"], "ok"),
    ("Circulating vaccine\u2011derived poliovirus type 2 \u2013 Chad",
     "Circulating vaccine\u2011derived poliovirus type 2", ["Chad"], "ok"),
])
def test_ok_titles(title, disease, places, status):
    r = parse_title(title)
    assert r["status"] == status and r["disease"] == disease and r["places"] == places

@pytest.mark.parametrize("title,status", [
    ("Mpox - Multi-country", "multi_country_unspecified"),
    ("Cholera – Multiple countries", "multi_country_unspecified"),
    ("Cholera – Global situation", "non_country"),
    ("Mpox – African Region", "non_country"),
    ("Hantavirus outbreak linked to cruise ship travel, Multi-locations", "multi_country_unspecified"),
    ("Multi-country monkeypox outbreak: situation update", "multi_country_unspecified"),
    ("Multi-country outbreak of cholera, external situation report #1 - 17 January 2023", "multi_country_unspecified"),
    ("SARS-CoV-2 Variants", "no_separator"),
    ("Middle East respiratory syndrome coronavirus (MERS-CoV)", "no_separator"),
    ("Rabies", "no_separator"),
    ("Multi-Country \u2013 Acute, severe hepatitis of unknown origin in children", "multi_country_unspecified"),
    ("International food safety event: infant formula contaminated with cereulide toxin - Multi-country", "multi_country_unspecified"),
    ("Cholera \u2013 Multi-country with a focus on countries experiencing current surges", "multi_country_unspecified"),
    ("Chikungunya outbreak", "no_separator"),
    ("Chikungunya-like illness", "no_separator"),
    ("", "empty_title"),
    (None, "empty_title"),
])
def test_known_failures(title, status):
    assert parse_title(title)["status"] == status

def test_clean_title_nbsp():
    assert clean_title("Cholera\xa0–\xa0Sudan") == "Cholera – Sudan"
