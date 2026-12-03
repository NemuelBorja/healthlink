"""ETL: operational MySQL -> star-schema warehouse (dim_*/fact_* tables in the same MySQL database).
Extract (v_visit_detail + appointments), Transform (clean/derive/de-identify), Load (idempotent upsert, one transaction),
reject log and reconciliation checks. Run: python etl.py"""
import json, datetime as dt, time
import database

def age_group(bd, day):
    try: a = (dt.date.fromisoformat(day) - dt.date.fromisoformat(bd)).days // 365
    except Exception: return 'Unknown'
    return '0-4' if a < 5 else '5-17' if a < 18 else '18-39' if a < 40 else '40-59' if a < 60 else '60+'
def dkey(day): return int(day.replace('-', ''))

def _all(c, sql, a=()): c.execute(sql, a); return c.fetchall()
def _one(c, sql, a=()): c.execute(sql, a); return c.fetchone()[0]
def _upsert(c, table, cols, rows, chunk=1000):
    if not rows: return
    upd = ', '.join(f'`{x}`=VALUES(`{x}`)' for x in cols)
    sql = f"INSERT INTO {table}({','.join('`'+x+'`' for x in cols)}) VALUES({','.join(['%s']*len(cols))}) ON DUPLICATE KEY UPDATE {upd}"
    for i in range(0, len(rows), chunk): c.executemany(sql, rows[i:i + chunk])

def run(conn=None):
    own = conn is None; conn = conn or database.get_db(); t0 = time.time(); start = dt.datetime.now().isoformat(timespec='seconds')
    c = conn.cursor(dictionary=True); k = conn.cursor()          # c = dict rows (extract), k = tuple rows (load/reconcile)
    try:
        if conn.in_transaction: conn.rollback()
        conn.start_transaction()
        k.execute('INSERT INTO etl_runs(started_at) VALUES(%s)', (start,)); run_id = k.lastrowid; rejects = []
        def rej(src_name, sid, why): rejects.append((run_id, src_name, sid, why, start))
        # ---- extract + transform dimensions
        ctr = _all(c, 'SELECT id,code,name,barangay FROM centers ORDER BY id LIMIT 1')
        ctr = ctr[0] if ctr else {'id': 1, 'code': 'NA', 'name': 'Unknown', 'barangay': ''}; center_key = ctr['id']
        _upsert(k, 'dim_center', ['center_key', 'center_id', 'code', 'name', 'barangay'], [(ctr['id'], ctr['id'], ctr['code'], ctr['name'], ctr['barangay'])])
        _upsert(k, 'dim_service', ['service_key', 'service_id', 'code', 'name'], [(r['id'], r['id'], r['code'], r['name']) for r in _all(c, 'SELECT id,code,name FROM services')])
        ref_day = _one(k, 'SELECT COALESCE(MAX(`day`), CURDATE()) FROM visits'); ref_day = str(ref_day)
        _upsert(k, 'dim_patient', ['patient_key', 'patient_id', 'sex', 'age_group', 'barangay'],      # de-identified: no name, mobile or birthdate loaded
                [(r['id'], r['id'], r['sex'] or 'Unknown', age_group(r['birthdate'], ref_day), r['barangay'] or 'Unknown') for r in _all(c, 'SELECT id,sex,birthdate,barangay FROM patients')])
        days = set(); good_v = []; src_v = 0
        for r in _all(c, 'SELECT * FROM v_visit_detail'):
            src_v += 1
            try: dt.date.fromisoformat(r['day'])
            except Exception: rej('visits', r['visit_id'], 'invalid day'); continue
            if r['wait_min'] is not None and r['wait_min'] < 0: rej('visits', r['visit_id'], 'negative wait time'); continue
            days.add(r['day']); good_v.append((r['visit_id'], dkey(r['day']), r['service_id'], r['patient_id'], center_key, 1 if r['appointment_id'] else 0,
                                               None if r['wait_min'] is None else float(r['wait_min']), None if r['service_min'] is None else float(r['service_min'])))
        good_a = []; src_a = 0
        for r in _all(c, 'SELECT id,patient_id,service_id,`day`,status FROM appointments'):
            src_a += 1
            try: dt.date.fromisoformat(r['day'])
            except Exception: rej('appointments', r['id'], 'invalid day'); continue
            days.add(r['day']); good_a.append((r['id'], dkey(r['day']), r['service_id'], r['patient_id'], center_key, r['status'], 1 if r['status'] == 'no_show' else 0))
        date_rows = []
        for day in sorted(days):
            d = dt.date.fromisoformat(day); date_rows.append((dkey(day), day, d.year, d.month, d.strftime('%Y-%m'), d.day, d.weekday(), d.strftime('%a'), 1 if d.weekday() >= 5 else 0))
        # ---- load (idempotent upsert, one transaction)
        _upsert(k, 'dim_date', ['date_key', 'full_date', 'year', 'month', 'month_label', 'day', 'weekday', 'weekday_name', 'is_weekend'], date_rows)
        
        # Remove stale facts from previous source datasets.
        k.execute('DELETE FROM fact_visits')
        k.execute('DELETE FROM fact_appointments')

        
        _upsert(k, 'fact_visits', ['visit_id', 'date_key', 'service_key', 'patient_key', 'center_key', 'via_appointment', 'wait_min', 'service_min'], good_v)
        _upsert(k, 'fact_appointments', ['appointment_id', 'date_key', 'service_key', 'patient_key', 'center_key', 'status', 'is_no_show'], good_a)
        if rejects: k.executemany('INSERT INTO etl_rejects(run_id,source,source_id,reason,`at`) VALUES(%s,%s,%s,%s,%s)', rejects)
        rec = reconcile(k, run_id, src_v, src_a); sec = round(time.time() - t0, 3)
        summary = {'run_id': run_id, 'source_visits': src_v, 'loaded_visits': len(good_v), 'source_appointments': src_a, 'loaded_appointments': len(good_a),
                   'rejected': len(rejects), 'seconds': sec, 'reconciliation': rec}
        k.execute('UPDATE etl_runs SET finished_at=%s,seconds=%s,summary=%s WHERE id=%s', (dt.datetime.now().isoformat(timespec='seconds'), sec, json.dumps(summary, default=str), run_id))
        conn.commit(); return summary
    except Exception:
        conn.rollback(); raise
    finally:
        c.close(); k.close()
        if own: conn.close()

def reconcile(k, run_id, src_v, src_a):
    rj = lambda src: _one(k, 'SELECT COUNT(*) FROM etl_rejects WHERE source=%s AND run_id=%s', (src, run_id))
    out = []; fv, fa = _one(k, 'SELECT COUNT(*) FROM fact_visits'), _one(k, 'SELECT COUNT(*) FROM fact_appointments'); rv, ra = rj('visits'), rj('appointments')
    out.append({'id': 'ETL-01', 'rule': 'source visits = loaded + rejected', 'source': src_v, 'warehouse': fv + rv, 'pass': src_v == fv + rv})
    out.append({'id': 'ETL-02', 'rule': 'appointments source = loaded + rejected', 'source': src_a, 'warehouse': fa + ra, 'pass': src_a == fa + ra})
    sv = {int(a): int(b) for a, b in _all(k, 'SELECT service_id,COUNT(*) FROM visits GROUP BY service_id')}
    wv = {int(a): int(b) for a, b in _all(k, 'SELECT s.service_id,COUNT(*) FROM fact_visits f JOIN dim_service s USING(service_key) GROUP BY s.service_id')}
    out.append({'id': 'ETL-03', 'rule': 'visit counts per service match', 'source': sv, 'warehouse': wv, 'pass': sv == wv})
    sm = round(float(_one(k, 'SELECT COALESCE(SUM(wait_min),0) FROM v_visit_detail')), 1); wm = round(float(_one(k, 'SELECT COALESCE(SUM(wait_min),0) FROM fact_visits')), 1)
    out.append({'id': 'ETL-04', 'rule': 'total waiting minutes match (aggregate)', 'source': sm, 'warehouse': wm, 'pass': abs(sm - wm) < 0.5})
    dup = _one(k, 'SELECT COUNT(*)-COUNT(DISTINCT visit_id) FROM fact_visits'); nul = _one(k, 'SELECT COUNT(*) FROM fact_visits WHERE date_key IS NULL OR service_key IS NULL OR patient_key IS NULL')
    out.append({'id': 'ETL-05', 'rule': 'no duplicate visit_id and no null foreign keys', 'source': 0, 'warehouse': int(dup + nul), 'pass': dup + nul == 0})
    orphan = _one(k, 'SELECT COUNT(*) FROM fact_visits f LEFT JOIN dim_patient p USING(patient_key) WHERE p.patient_key IS NULL')
    out.append({'id': 'ETL-06', 'rule': 'every fact row has a patient dimension row', 'source': 0, 'warehouse': int(orphan), 'pass': orphan == 0})
    return out

def last_run(conn=None):
    own = conn is None; conn = conn or database.get_db(); k = conn.cursor()
    try: k.execute('SELECT finished_at FROM etl_runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1'); r = k.fetchone(); return r[0] if r else None
    finally:
        k.close()
        if own: conn.close()

def bi_summary(conn=None):
    own = conn is None; conn = conn or database.get_db(); c = conn.cursor(dictionary=True)
    def q(sql): c.execute(sql); return [{'label': r['label'], 'value': float(r['value']) if r['value'] is not None else None} for r in c.fetchall()]
    try:
        return {'visits_by_service': q('SELECT s.name label, COUNT(*) value FROM fact_visits f JOIN dim_service s USING(service_key) GROUP BY s.name ORDER BY value DESC'),
                'monthly_visits': q('SELECT d.month_label label, COUNT(*) value FROM fact_visits f JOIN dim_date d USING(date_key) GROUP BY d.month_label ORDER BY d.month_label'),
                'avg_wait_by_service': q('SELECT s.name label, ROUND(AVG(f.wait_min),1) value FROM fact_visits f JOIN dim_service s USING(service_key) WHERE f.wait_min IS NOT NULL GROUP BY s.name ORDER BY value DESC'),
                'no_show_rate_monthly': q('SELECT d.month_label label, ROUND(100.0*SUM(a.is_no_show)/COUNT(*),1) value FROM fact_appointments a JOIN dim_date d USING(date_key) GROUP BY d.month_label ORDER BY d.month_label'),
                'visits_by_weekday': q('SELECT d.weekday_name label, COUNT(*) value FROM fact_visits f JOIN dim_date d USING(date_key) GROUP BY d.weekday, d.weekday_name ORDER BY d.weekday'),
                'visits_by_age_group': q('SELECT p.age_group label, COUNT(*) value FROM fact_visits f JOIN dim_patient p USING(patient_key) GROUP BY p.age_group ORDER BY p.age_group')}
    finally:
        c.close()
        if own: conn.close()

if __name__ == '__main__': print(json.dumps(run(), indent=1, default=str))
