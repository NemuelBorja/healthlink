"""Runs the ETL twice against the seeded database and writes Appendix-E style evidence (reconciliation, idempotence, BI output)."""
import os, sys, json, datetime as dt
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import database, etl
t0 = dt.datetime.now().astimezone().isoformat(timespec='seconds'); r1 = etl.run(); r2 = etl.run(); t1 = dt.datetime.now().astimezone().isoformat(timespec='seconds')
conn = database.get_db(); k = conn.cursor(); counts = {}
for t in ('dim_date', 'dim_service', 'dim_patient', 'dim_center', 'fact_visits', 'fact_appointments', 'etl_rejects'):
    k.execute(f'SELECT COUNT(*) FROM {t}'); counts[t] = k.fetchone()[0]
conn.close()
idem = r1['loaded_visits'] == r2['loaded_visits'] and counts['fact_visits'] == r1['loaded_visits']
out = {'etl_job': 'etl.py (full-refresh idempotent upsert)', 'run_start': t0, 'run_end': t1, 'source_to_target': 'visits/appointments/patients/services/centers -> fact_visits, fact_appointments, dim_*',
       'first_run': r1, 'second_run': r2, 'warehouse_row_counts': counts, 'idempotent_repeat_run': idem, 'bi': etl.bi_summary()}
os.makedirs(os.path.join(ROOT, 'evidence', 'etl'), exist_ok=True); json.dump(out, open(os.path.join(ROOT, 'evidence', 'etl', 'E-ETL-01_etl_validation.json'), 'w'), indent=1, default=str)
md = ['# ETL and warehouse validation (Appendix E)', f'Run {t0} → {t1}. Source {r1["source_visits"]} visits, {r1["source_appointments"]} appointments. Loaded {r1["loaded_visits"]} / {r1["loaded_appointments"]}; rejected {r1["rejected"]}. First-run duration {r1["seconds"]} s.', '',
      '| Check | Rule | Source | Warehouse | Result |', '|---|---|---|---|---|'] + [f"| {x['id']} | {x['rule']} | {x['source']} | {x['warehouse']} | {'PASS' if x['pass'] else 'FAIL'} |" for x in r1['reconciliation']] + ['', f'Repeat-run behaviour: second run loaded the same {r2["loaded_visits"]} visits; fact_visits stays at {counts["fact_visits"]} rows (idempotent = {idem}).', f'Warehouse row counts: {counts}']
open(os.path.join(ROOT, 'evidence', 'etl', 'E-ETL-01_etl_validation.md'), 'w').write('\n'.join(md)); print('\n'.join(md))
