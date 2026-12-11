# Validation report

| check | description | passed | failing_rows |
|---|---|---|---|
| valid_country_code | code is a known ISO3 from WB/GHO | True | 0 |
| no_regional_aggregates | no World Bank aggregate codes | True | 0 |
| iso_week_1_to_53 | week between 1 and 53 | True | 0 |
| week_start_is_monday | week_start_utc is a Monday | True | 0 |
| iso_year_week_consistent | iso_year/iso_week match week_start_utc | True | 0 |
| no_future_dates | week starts before now (UTC) | True | 0 |
| inside_window | week inside configured window | True | 0 |
| unique_country_week | one row per country/iso_year/iso_week | True | 0 |
| counts_non_negative | all report counts >= 0 | True | 0 |
| total_equals_disease_sum | total_reports == sum of disease columns | True | 0 |
| income_level_present | income_level not empty | True | 0 |
| disease_not_null | every report row has a disease | True | 0 |
| population_positive | any population value present must be > 0 | True | 0 |
| population_year_valid | population year present whenever a population value is present | True | 0 |
| population_unique_country | each country appears exactly once in the population file | True | 0 |
| population_matches_wb | population country codes exist in the World Bank master | True | 0 |
| row_counts_reconcile | raw items + explode extra == rejected + final rows | True | 0 |

## Row reconciliation

- raw articles: 3200
- extra rows from splitting multi-country titles: +27
- rejected: {'parse': 61, 'clean': 10, 'dates': 2818}
- final report-country rows: 338
- 3227 == 3227 -> **OK**