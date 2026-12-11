# Visualization notes

_Draft findings are computed from the data; edit them with your interpretation._

## 01 Reports per week
Peak week starts 2022-04-25 with 6 reports; median week has 1; 158 weeks have none.

## 02 Top 10 diseases
'ebola virus disease' leads with 64 reports (counted as reports, not countries: a multi-country report counts once).

## 03 Reports by income group
'Low income' has the most reports (116). A report naming countries from two groups counts in both.

## 04 Missing values
Before cleaning 'country_code' is missing in 2.9% of rows at country-row level. After cleaning those rows are rejected; the only gaps left are country_name, iso2, population, population_year, region for countries the World Bank does not list.

## 05 Reports per week, before vs after
Over the same 362 weeks the mean is 1.06 reports per week before cleaning and 0.87 after; 130 weeks are empty before and 158 after. The gap is reports removed by cleaning (no country in the title, unmatched names, regions).

## 06 Merge outcome
326 weekly rows matched a World Bank country; 6 did not; 134 countries never appear in the reports.
