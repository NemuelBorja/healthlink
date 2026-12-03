# ETL and warehouse validation (Appendix E)
Run 2026-12-03T20:50:06+08:00 → 2026-12-03T20:50:09+08:00. Source 10684 visits, 10537 appointments. Loaded 10684 / 10537; rejected 0. First-run duration 1.628 s.

| Check | Rule | Source | Warehouse | Result |
|---|---|---|---|---|
| ETL-01 | source visits = loaded + rejected | 10684 | 10684 | PASS |
| ETL-02 | appointments source = loaded + rejected | 10537 | 10537 | PASS |
| ETL-03 | visit counts per service match | {1: 4756, 2: 2063, 3: 1604, 4: 2261} | {1: 4756, 2: 2063, 3: 1604, 4: 2261} | PASS |
| ETL-04 | total waiting minutes match (aggregate) | 271855.7 | 271855.7 | PASS |
| ETL-05 | no duplicate visit_id and no null foreign keys | 0 | 0 | PASS |
| ETL-06 | every fact row has a patient dimension row | 0 | 0 | PASS |

Repeat-run behaviour: second run loaded the same 10684 visits; fact_visits stays at 10684 rows (idempotent = True).
Warehouse row counts: {'dim_date': 180, 'dim_service': 4, 'dim_patient': 5000, 'dim_center': 1, 'fact_visits': 10684, 'fact_appointments': 10537, 'etl_rejects': 0}