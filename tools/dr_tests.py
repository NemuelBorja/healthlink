"""Backup/restore, replica consistency and failover tests on MySQL (TC-DR-01..03). Writes evidence/recovery/.
Usage: python tools/dr_tests.py [--src SCHEMA] [--prefix hl_dr] [--keep]
Works only on scratch schemas <prefix>_primary and <prefix>_replica (copies of the source schema); the source schema is only read (mysqldump).
The DB user needs CREATE/DROP/ALL on `<prefix>%` schemas, e.g. as root:  GRANT ALL ON `hl\\_dr\\_%`.* TO 'healthlink_user'@'localhost';"""
import os, sys, json, subprocess, tempfile, time, datetime as dt, argparse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import ha
ap = argparse.ArgumentParser(); ap.add_argument('--src', default=os.getenv('DB_NAME')); ap.add_argument('--prefix', default='hl_dr'); ap.add_argument('--keep', action='store_true'); a = ap.parse_args()
if not a.src: sys.exit('Source schema unknown: set DB_NAME in .env or pass --src')
prim, rep = f'{a.prefix}_primary', f'{a.prefix}_replica'
if a.src in (prim, rep): sys.exit('Source schema must differ from the scratch schemas')
OUT = os.path.join(ROOT, 'evidence', 'recovery'); os.makedirs(OUT, exist_ok=True)
tmp = tempfile.mkdtemp(); bdir = os.path.join(tmp, 'backups'); stamp = lambda: dt.datetime.now().astimezone().isoformat(timespec='milliseconds')
def one(schema, sql, p=()):
    c = ha.connect(schema); k = c.cursor(); k.execute(sql, p); r = k.fetchone()[0]; k.close(); c.close(); return r
def cnt(schema, t='visits'): return one(schema, f'SELECT COUNT(*) FROM `{t}`')
def write_rows(schema, n):
    c = ha.connect(schema); k = c.cursor(); k.execute('SELECT id FROM patients ORDER BY id LIMIT 5000'); pids = [r[0] for r in k.fetchall()]
    k.execute('SELECT MIN(id) FROM services'); sid = k.fetchone()[0]; k.execute('SELECT MIN(id) FROM users'); uid = k.fetchone()[0]
    k.executemany('INSERT INTO visits(patient_id,service_id,`day`,ticket_id,handled_by,remarks) VALUES(%s,%s,%s,NULL,%s,%s)', [(pids[i % len(pids)], sid, '2026-12-02', uid, 'dr-test') for i in range(n)]); c.commit(); k.close(); c.close()
res = {}
try:
    for s in (prim, rep): ha.drop_schema(s)
    ha.replicate(a.src, prim)                                              # scratch primary = copy of the source schema
    # ---- TC-DR-01 backup -> failure -> restore
    state0 = {'visits': cnt(prim), 'patients': cnt(prim, 'patients'), 'audit_log': cnt(prim, 'audit_log')}; fp0 = ha.fingerprint(prim)
    b = ha.backup(prim, bdir); write_rows(prim, 25); lost_expected = 25      # 25 rows written AFTER the backup
    t_fail = time.time(); ts_stop = stamp(); ha.drop_schema(prim)           # simulated loss of the primary database
    r = ha.restore(b['path'], prim, prim); t_ok = time.time(); ts_ok = stamp(); fp1 = ha.fingerprint(prim)
    res['TC-DR-01'] = {'initial_state': state0, 'backup_file': os.path.basename(b['path']), 'sha256': b['sha256'], 'backup_seconds': b['seconds'], 'backup_bytes': b['bytes'], 'failure': 'primary schema dropped after 25 post-backup writes (simulated)',
      'time_stopped': ts_stop, 'time_restored': ts_ok, 'restore_seconds': r['seconds'], 'downtime_seconds': round(t_ok - t_fail, 3), 'restored_matches_backup_state': fp1 == fp0,
      'rows_lost_since_backup': state0['visits'] + lost_expected - cnt(prim), 'integrity_check': r['integrity_check'], 'checksum_ok': r['checksum_ok'], 'pass': fp1 == fp0 and r['checksum_ok'] and r['integrity_check'] == 'ok'}
    # ---- TC-DR-03 replica consistency + lag
    rp = ha.replicate(prim, rep); c1 = ha.compare(prim, rep)
    t_w = time.time(); write_rows(prim, 10); c2 = ha.compare(prim, rep); rp2 = ha.replicate(prim, rep); lag = rp2['finished_at'] - t_w; c3 = ha.compare(prim, rep)
    res['TC-DR-03'] = {'replication_mode': 'asynchronous snapshot (mysqldump logical copy into a replica schema)', 'initial_sync_seconds': rp['seconds'], 'identical_after_sync': c1['identical'], 'rows_compared': c1['rows_total'],
      'differences_after_10_new_writes': c2['differences'], 'replication_lag_seconds': round(lag, 3), 'identical_after_resync': c3['identical'], 'pass': c1['identical'] and not c2['identical'] and c3['identical']}
    # ---- TC-DR-02 failover: primary becomes unavailable, application is started against the replica (manual promotion)
    write_rows(prim, 7); unreplicated = 7                                   # writes after the last replication = RPO exposure
    from werkzeug.security import generate_password_hash
    c = ha.connect(rep); k = c.cursor()
    k.execute("INSERT INTO users(username,password_hash,full_name,role,active) VALUES('dr_admin',%s,'DR Test Admin','admin',1)", (generate_password_hash('Dr-Test-Passw0rd!'),)); c.commit(); k.close(); c.close()
    t_stop = time.time(); ts_stop2 = stamp(); ha.drop_schema(prim)           # primary gone
    code = ("import app,json\nc=app.app.test_client();H={'X-Requested-With':'healthlink'}\n"
            "r=c.post('/api/login',json={'username':'dr_admin','password':'Dr-Test-Passw0rd!'},headers=H)\n"
            "w=c.post('/api/patients',json={'full_name':'Failover Check Patient','birthdate':'1999-09-09','mobile':'09170000001'},headers=H)\n"
            "print(json.dumps({'login':r.status_code,'write':w.status_code}))")
    env = dict(os.environ, DB_NAME=rep, HEALTHLINK_NOSQL=os.path.join(tmp, 'ev.json'), HEALTHLINK_ADMIN_PASSWORD='Seed-Only-Passw0rd!')
    out = subprocess.run([sys.executable, '-c', code], cwd=ROOT, env=env, capture_output=True, text=True); t_up = time.time()
    try: st = json.loads(out.stdout.strip().splitlines()[-1])
    except Exception: st = {'error': (out.stderr or out.stdout)[-300:]}
    res['TC-DR-02'] = {'failure': 'primary schema dropped (simulated outage)', 'time_stopped': ts_stop2, 'service_on_replica_after_seconds': round(t_up - t_stop, 3), 'application_status': st, 'writes_not_yet_replicated': unreplicated,
      'failover_method': 'manual: start application with DB_NAME pointing to the replica schema', 'pass': st.get('login') == 200 and st.get('write') in (200, 201)}
    res['environment'] = {'mysql': one(rep, 'SELECT VERSION()'), 'source_schema': a.src, 'timezone': time.tzname[0], 'db_rows_visits': state0['visits']}
finally:
    if not a.keep:
        for s in (prim, rep):
            try: ha.drop_schema(s)
            except Exception as e: print('WARNING: could not drop scratch schema', s, e)
if len(res) < 4: sys.exit('DR tests did not complete')
json.dump(res, open(os.path.join(OUT, 'E-DR-01_recovery_tests.json'), 'w', encoding='utf-8'), indent=1, default=str)
d1, d2, d3 = res['TC-DR-01'], res['TC-DR-02'], res['TC-DR-03']
open(os.path.join(OUT, 'E-DR-01_recovery_tests.md'), 'w', encoding='utf-8').write(f"""# Recovery test record (Appendix D format) — MySQL
Tests run on scratch schemas `{prim}` / `{rep}` copied from `{a.src}`; the source schema was only read.

| Field | TC-DR-01 Restore from backup |
|---|---|
| Date | {stamp()} |
| Initial state | {d1['initial_state']} |
| Backup file / SHA-256 | {d1['backup_file']} / {d1['sha256']} ({d1['backup_bytes']} bytes, {d1['backup_seconds']} s) |
| Failure simulated | {d1['failure']} |
| Service stopped / restored | {d1['time_stopped']} / {d1['time_restored']} |
| Restore duration / downtime | {d1['restore_seconds']} s / {d1['downtime_seconds']} s |
| Data loss since backup | {d1['rows_lost_since_backup']} rows (writes after the last backup are NOT recoverable from backup alone) |
| Restored state equals backup state | {d1['restored_matches_backup_state']} (dump completeness check={d1['integrity_check']}) |
| Result | {'PASS' if d1['pass'] else 'FAIL'} |

## TC-DR-03 Replica consistency
Mode: {d3['replication_mode']}. Initial sync {d3['initial_sync_seconds']} s; identical={d3['identical_after_sync']} over {d3['rows_compared']} rows.
After 10 new primary writes the replica differed ({d3['differences_after_10_new_writes']}); re-sync lag {d3['replication_lag_seconds']} s; identical after resync={d3['identical_after_resync']}. Result: {'PASS' if d3['pass'] else 'FAIL'}

## TC-DR-02 Failover
Primary stopped at {d2['time_stopped']}. Application served logins and writes from the replica after {d2['service_on_replica_after_seconds']} s ({d2['failover_method']}). Status: {d2['application_status']}.
{d2['writes_not_yet_replicated']} writes made after the last replication were not on the replica (RPO exposure of snapshot replication). Result: {'PASS' if d2['pass'] else 'FAIL'}
""")
print(json.dumps({k: res[k]['pass'] for k in ('TC-DR-01', 'TC-DR-02', 'TC-DR-03')}), json.dumps(d1, default=str)[:400])
