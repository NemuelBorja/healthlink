"""Emerging-technology experiment (MySQL): MEMORY-engine snapshot as a read cache for dashboard/report queries vs the InnoDB tables.
Per-session TEMPORARY MEMORY tables are loaded from the operational tables (only the columns the reports read, with BTREE indexes that mirror
migration 003), then the same four report queries run alternately on InnoDB and on the snapshot (2 warm-ups + 30 trials each, one connection).
Read-only on the operational tables. Usage: python tools/emerging.py [--db SCHEMA] [--trials 30]"""
import os, sys, json, argparse, statistics, time, datetime as dt
from decimal import Decimal
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
ap = argparse.ArgumentParser(); ap.add_argument('--db', default=None); ap.add_argument('--trials', type=int, default=30); a = ap.parse_args()
if a.db: os.environ['DB_NAME'] = a.db
import database
conn = database.get_db(); c = conn.cursor()
def one(sql, p=()): c.execute(sql, p); return c.fetchone()[0]
def rows(sql, p=()): c.execute(sql, p); return c.fetchall()
schema = one('SELECT DATABASE()'); version = one('SELECT VERSION()')
c.execute('SET SESSION max_heap_table_size = 268435456')                       # 256 MiB, so the snapshot is not capped at the 16 MiB default
mx = one('SELECT MAX(`day`) FROM visits'); hi = '9999-12-31'; lo = (dt.date.fromisoformat(mx) - dt.timedelta(days=89)).isoformat()

t0 = time.perf_counter()                                                        # ---- build the in-memory snapshot
SNAP = [
 ('m_services', 'SELECT id, name FROM services', 'ALTER TABLE m_services ADD PRIMARY KEY (id)'),
 ('m_visits', 'SELECT `day`, service_id FROM visits', 'ALTER TABLE m_visits ADD INDEX ix_m_visits_day_service USING BTREE (`day`, service_id)'),
 ('m_tickets', 'SELECT `day`, service_id, created_at, called_at FROM tickets', 'ALTER TABLE m_tickets ADD INDEX ix_m_tickets_day USING BTREE (`day`, called_at)'),
 ('m_sms', 'SELECT event FROM sms_outbox', None)]
for name, select, index in SNAP:
    c.execute(f'DROP TEMPORARY TABLE IF EXISTS {name}'); c.execute(f'CREATE TEMPORARY TABLE {name} ENGINE=MEMORY AS {select}')
    if index: c.execute(index)
load_ms = (time.perf_counter() - t0) * 1000
snap_rows = {n: one(f'SELECT COUNT(*) FROM {n}') for n, _, _ in SNAP}

W = {  # workload: (InnoDB SQL, MEMORY SQL, params)
 'visits per service (90 d)': ('SELECT s.name,COUNT(*) FROM visits v JOIN services s ON s.id=v.service_id WHERE v.`day` BETWEEN %s AND %s GROUP BY s.name',
                               'SELECT s.name,COUNT(*) FROM m_visits v JOIN m_services s ON s.id=v.service_id WHERE v.`day` BETWEEN %s AND %s GROUP BY s.name', (lo, hi)),
 'daily visit trend (90 d)': ('SELECT `day`,COUNT(*) FROM visits WHERE `day` BETWEEN %s AND %s GROUP BY `day`',
                              'SELECT `day`,COUNT(*) FROM m_visits WHERE `day` BETWEEN %s AND %s GROUP BY `day`', (lo, hi)),
 'average wait by service (90 d)': ('SELECT service_id,AVG(TIMESTAMPDIFF(SECOND,created_at,called_at)/60) FROM tickets WHERE called_at IS NOT NULL AND `day` BETWEEN %s AND %s GROUP BY service_id',
                                    'SELECT service_id,AVG(TIMESTAMPDIFF(SECOND,created_at,called_at)/60) FROM m_tickets WHERE called_at IS NOT NULL AND `day` BETWEEN %s AND %s GROUP BY service_id', (lo, hi)),
 'SMS events by type': ('SELECT event,COUNT(*) FROM sms_outbox GROUP BY event', 'SELECT event,COUNT(*) FROM m_sms GROUP BY event', ())}

def same(x, y, tol=0.01):
    """Row sets equal; numeric cells (AVG results) may differ by < tol, other cells must match exactly."""
    if len(x) != len(y): return False
    for r1, r2 in zip(x, y):
        for u, v in zip(r1, r2):
            if isinstance(u, (int, float, Decimal)) and isinstance(v, (int, float, Decimal)):
                if abs(float(u) - float(v)) >= tol: return False
            elif u != v: return False
    return True
def once(sql, p):
    s = time.perf_counter(); rows(sql, p); return (time.perf_counter() - s) * 1000
res = []
for name, (disk_sql, mem_sql, p) in W.items():
    rd, rm = sorted(rows(disk_sql, p)), sorted(rows(mem_sql, p))                                                              # same answer, or the comparison is meaningless
    if not same(rd, rm): sys.exit(f'snapshot result differs from InnoDB for: {name}\nInnoDB: {rd}\nMEMORY: {rm}')
    for _ in range(2): once(disk_sql, p); once(mem_sql, p)                                                                   # warm-up
    d, m = [], []
    for _ in range(a.trials): d.append(once(disk_sql, p)); m.append(once(mem_sql, p))                                       # alternate to share cache/CPU conditions
    dm, mm = statistics.median(d), statistics.median(m)
    res.append({'workload': name, 'disk_ms': round(dm, 3), 'memory_ms': round(mm, 3), 'speedup_x': round(dm / mm, 2), 'trials': a.trials})
for n, _, _ in SNAP: c.execute(f'DROP TEMPORARY TABLE IF EXISTS {n}')
conn.close()
out = {'technology': f'MySQL {version} MEMORY storage engine (per-session TEMPORARY tables with BTREE indexes) vs InnoDB', 'schema': schema,
       'problem': 'Dashboard/report aggregates are read-heavy; reading a periodically refreshed in-memory snapshot could offload the InnoDB primary.',
       'trials_per_workload': a.trials, 'warmup': '2 executions per engine; InnoDB buffer pool is warm, single connection', 'snapshot_load_ms': round(load_ms, 1),
       'snapshot_rows': snap_rows, 'date_window': [lo, mx], 'results': res,
       'tradeoff': 'Snapshot is stale until reloaded, costs RAM for the copied columns, is lost on disconnect/restart, MEMORY tables cannot hold TEXT/BLOB columns, '
                   'and writes still go to InnoDB. With a warm buffer pool the same data is already in RAM, so a large gain is not expected.'}
os.makedirs(os.path.join(ROOT, 'evidence', 'emerging'), exist_ok=True)
json.dump(out, open(os.path.join(ROOT, 'evidence', 'emerging', 'E-TECH-01_inmemory_experiment.json'), 'w'), indent=1)
print(json.dumps(out, indent=1))