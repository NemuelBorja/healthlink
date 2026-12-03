"""ETL/BI tests against a live MySQL database (the one in .env). Skipped when MySQL or migration 004 is unavailable.
Run against a disposable/dev database: the ETL writes dim_*/fact_* tables (full-refresh upsert)."""
import os, sys, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import database, etl
    _c = database.get_db(); _k = _c.cursor(); _k.execute('SELECT COUNT(*) FROM fact_visits'); _k.close(); _c.close()
except Exception as e:
    pytest.skip(f'MySQL warehouse not available: {e}', allow_module_level=True)

def _count(t):
    c = database.get_db(); k = c.cursor(); k.execute(f'SELECT COUNT(*) FROM {t}'); n = k.fetchone()[0]; k.close(); c.close(); return n

def test_etl_reconciliation_and_idempotence():
    r1 = etl.run(); assert all(x['pass'] for x in r1['reconciliation']), r1['reconciliation']
    r2 = etl.run(); assert r2['loaded_visits'] == r1['loaded_visits']
    assert _count('fact_visits') == r1['loaded_visits'] and _count('dim_service') >= 3

def test_warehouse_is_deidentified():
    c = database.get_db(); k = c.cursor(); k.execute('SHOW COLUMNS FROM dim_patient'); cols = {r[0] for r in k.fetchall()}; k.close(); c.close()
    assert not ({'full_name', 'mobile', 'birthdate'} & cols)

def test_bi_summary_has_three_plus_visuals():
    d = etl.bi_summary(); assert sum(1 for k in ('visits_by_service', 'monthly_visits', 'avg_wait_by_service', 'no_show_rate_monthly') if d.get(k)) >= 3
