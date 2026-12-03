"""Before/after query benchmark with EXPLAIN plans on MySQL. Usage: python tools/benchmark.py [--db SCHEMA] [--runs 15] [--yes]
It temporarily DROPS the 003 performance indexes on the target database to measure the 'before' state, then re-creates them
(also on error). Run it on a copy/scratch schema, or confirm with --yes to use the schema from .env. Never run it while the app is serving users.
Note: InnoDB needs an index on every foreign-key column, so for indexes that back a FK (visits.patient_id, sms_outbox.patient_id) the 'before' state keeps
a plain single-column index instead of no index. Q-01 'before' differs in SQL (lower(full_name) cannot use an index); the UNIQUE(full_name,birthdate) key exists in both states."""
import os, re, sys, json, csv, statistics, time, argparse, platform, datetime as dt
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
ap = argparse.ArgumentParser(); ap.add_argument('--db', default=None); ap.add_argument('--runs', type=int, default=15); ap.add_argument('--yes', action='store_true'); a = ap.parse_args()
if a.db: os.environ['DB_NAME'] = a.db
import database
OUT = os.path.join(ROOT, 'evidence', 'performance'); os.makedirs(OUT, exist_ok=True)
conn = database.get_db(); c = conn.cursor()
def one(sql, p=()): c.execute(sql, p); return c.fetchone()[0]
def rows(sql, p=()): c.execute(sql, p); return c.fetchall()
schema = one('SELECT DATABASE()')
if not a.db and not a.yes: sys.exit(f'This drops and re-creates indexes on schema "{schema}". Use --db <scratch schema> or confirm with --yes.')
print('Benchmarking schema:', schema)
idx_sql = open(os.path.join(ROOT, 'db', 'migrations', 'mysql', '003_indexes.sql'), encoding='utf-8').read()
IDX = re.findall(r'CREATE INDEX (\w+)\s+ON (\w+)\(([^)]*)\)', idx_sql)       # (name, table, "cols")
N = lambda t: one(f'SELECT COUNT(*) FROM {t}')
c.execute('SET SESSION information_schema_stats_expiry=0')
lo_hi = rows('SELECT MIN(`day`),MAX(`day`) FROM visits')[0]; hi = dt.date.fromisoformat(lo_hi[1]); lo = (hi - dt.timedelta(days=29)).isoformat(); hi = hi.isoformat()
pats = rows('SELECT full_name,birthdate FROM patients WHERE id%25=0 LIMIT 200'); pids = [r[0] for r in rows('SELECT id FROM patients WHERE id%25=1 LIMIT 200')]
uid = one('SELECT MIN(id) FROM users')
Q = [
 ('Q-01', 'Patient identity lookup at booking (200 lookups/run)', 'SELECT * FROM patients WHERE lower(full_name)=lower(%s) AND birthdate=%s', 'SELECT * FROM patients WHERE full_name=%s AND birthdate=%s', pats, N('patients')),
 ('Q-02', 'Report: visits per service, last 30 days (JOIN + GROUP BY)', 'SELECT s.name,COUNT(*) n FROM visits v JOIN services s ON s.id=v.service_id WHERE v.`day` BETWEEN %s AND %s GROUP BY s.name', None, [(lo, hi)], N('visits')),
 ('Q-03', 'Report: appointment status counts, last 30 days', 'SELECT status,COUNT(*) n FROM appointments WHERE `day` BETWEEN %s AND %s GROUP BY status', None, [(lo, hi)], N('appointments')),
 ('Q-04', 'Patient visit history (200 patients/run)', 'SELECT v.`day`,s.name FROM visits v JOIN services s ON s.id=v.service_id WHERE v.patient_id=%s ORDER BY v.`day` DESC', None, [(p,) for p in pids], N('visits')),
 ('Q-05', 'Report: average waiting time, last 30 days', 'SELECT ROUND(AVG(TIMESTAMPDIFF(SECOND,created_at,called_at)/60),1) FROM tickets WHERE called_at IS NOT NULL AND `day` BETWEEN %s AND %s', None, [(lo, hi)], N('tickets')),
]
def timeit(sql, params):
    for p in params[:2]: rows(sql, p)                                        # warm-up
    t = []
    for _ in range(a.runs):
        s = time.perf_counter()
        for p in params: rows(sql, p)
        t.append((time.perf_counter() - s) * 1000)
    return t
def plan(sql, p):
    c.execute('EXPLAIN ' + sql, p); cols = [d[0] for d in c.description]; out = []
    for r in c.fetchall(): d = dict(zip(cols, r)); out.append(f"{d.get('table')}: type={d.get('type')} key={d.get('key')} rows~{d.get('rows')}" + (f" extra={d['Extra']}" if d.get('Extra') else ''))
    return out
tables = ('patients', 'appointments', 'tickets', 'visits', 'sms_outbox')
def used():
    for t in tables: c.execute(f'ANALYZE TABLE {t}'); c.fetchall()
    return int(one('SELECT COALESCE(SUM(data_length+index_length),0) FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name IN (%s,%s,%s,%s,%s)', tables))
def drop():
    for name, tbl, cols in IDX:
        try: c.execute(f'DROP INDEX {name} ON {tbl}')
        except Exception as e:
            if getattr(e, 'errno', None) == 1553:                              # index backs a foreign key: swap for a plain FK index
                first = cols.split(',')[0].strip(); c.execute(f'ALTER TABLE {tbl} DROP INDEX {name}, ADD INDEX fkb_{name} ({first})')
            elif getattr(e, 'errno', None) != 1091: raise                      # 1091 = already absent
def create():
    for name, tbl, cols in IDX:
        c.execute(f'SHOW INDEX FROM {tbl} WHERE Key_name=%s', (name,))
        if not c.fetchall(): c.execute(f'CREATE INDEX {name} ON {tbl}({cols})')
        c.execute(f'SHOW INDEX FROM {tbl} WHERE Key_name=%s', (f'fkb_{name}',))
        if c.fetchall(): c.execute(f'DROP INDEX fkb_{name} ON {tbl}')
def write_cost():
    # database.py opens connections with autocommit=True, so a bare rollback() is a no-op and the rows would stay in the real schema.
    # start_transaction() makes the rollback effective; the row-count check proves nothing was left behind.
    before = N('visits'); conn.start_transaction()
    try:
        s = time.perf_counter()
        c.executemany('INSERT INTO visits(patient_id,service_id,`day`,ticket_id,handled_by,remarks) VALUES(%s,%s,%s,NULL,%s,NULL)', [(1 + i % 5000, 1 + i % 4, hi, uid) for i in range(5000)])
        ms = (time.perf_counter() - s) * 1000
    finally: conn.rollback()
    if N('visits') != before: raise RuntimeError('write_cost left rows in visits: rollback did not take effect')
    return ms
res = {}
try:
    drop(); size0 = used()
    for qid, purpose, sb, sa, params, nrows in Q: res[qid] = {'before': timeit(sb, params), 'plan_before': plan(sb, params[0])}
    w0 = statistics.median(write_cost() for _ in range(5)); create(); size1 = used()
    for qid, purpose, sb, sa, params, nrows in Q: sql = sa or sb; res[qid]['after'] = timeit(sql, params); res[qid]['plan_after'] = plan(sql, params[0])
    w1 = statistics.median(write_cost() for _ in range(5))
finally:
    try: create()                                                              # always leave the 003 indexes in place
    except Exception as e: print('WARNING: could not restore indexes automatically, re-apply 003_indexes.sql:', e)
rows_out = []; md = ['| Query | Purpose | Rows in table | Before median (ms) | After median (ms) | Change (%) | Plan before → after |', '|---|---|---|---|---|---|---|']
raw = open(os.path.join(OUT, 'E-PERF-02_raw_timings.csv'), 'w', newline='', encoding='utf-8'); w = csv.writer(raw); w.writerow(['query', 'phase', 'run', 'ms'])
for qid, purpose, sb, sa, params, nrows in Q:
    r = res[qid]; b, af = statistics.median(r['before']), statistics.median(r['after']); ch = (b - af) / b * 100
    for ph in ('before', 'after'):
        for i, v in enumerate(r[ph], 1): w.writerow([qid, ph, i, round(v, 3)])
    md.append(f"| {qid} | {purpose} | {nrows} | {b:.2f} | {af:.2f} | {ch:.1f}{' (regression)' if ch < 0 else ''} | {'; '.join(r['plan_before'])[:80]} → {'; '.join(r['plan_after'])[:80]} |")
    rows_out.append({'query': qid, 'purpose': purpose, 'rows': nrows, 'before_ms': round(b, 3), 'after_ms': round(af, 3), 'change_pct': round(ch, 1), 'plan_before': r['plan_before'], 'plan_after': r['plan_after'], 'sql_before': sb, 'sql_after': sa or sb})
raw.close()
env = {'os': platform.platform(), 'cpu': platform.processor() or platform.machine(), 'python': sys.version.split()[0], 'mysql': one('SELECT VERSION()'), 'schema': schema, 'runs_per_query': a.runs,
       'warmup': '2 executions, same connection (warm InnoDB buffer pool)', 'concurrency': 'single connection', 'rows': {t: N(t) for t in tables},
       'bytes_used_without_indexes': size0, 'bytes_used_with_indexes': size1, 'insert_5000_visits_ms_without_indexes': round(w0, 1), 'insert_5000_visits_ms_with_indexes': round(w1, 1), 'date_window': [lo, hi],
       'baseline_note': 'FK-backing indexes cannot be dropped in InnoDB; "before" keeps a single-column FK index where a 003 index backed a foreign key'}
json.dump({'environment': env, 'results': rows_out}, open(os.path.join(OUT, 'E-PERF-01_benchmark.json'), 'w', encoding='utf-8'), indent=1, default=str)
open(os.path.join(OUT, 'E-PERF-01_benchmark.md'), 'w', encoding='utf-8').write('# Query benchmark (before/after) — MySQL\n\nImprovement = (before − after) / before × 100. Median of %d runs.\n\n' % a.runs + '\n'.join(md) +
  '\n\n## Environment and tradeoff\n```json\n' + json.dumps(env, indent=1, default=str) + '\n```\n\n## Full SQL and plans\n' + '\n'.join(f"### {r['query']}\nBefore SQL: `{r['sql_before']}`\n\nBefore plan: {r['plan_before']}\n\nAfter SQL: `{r['sql_after']}`\n\nAfter plan: {r['plan_after']}\n" for r in rows_out))
print('\n'.join(md)); print(json.dumps({k: env[k] for k in ('bytes_used_without_indexes', 'bytes_used_with_indexes', 'insert_5000_visits_ms_without_indexes', 'insert_5000_visits_ms_with_indexes')}))
c.close(); conn.close()
