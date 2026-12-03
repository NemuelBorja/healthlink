"""Database-level access-control and transport evidence (template 5.2, 5.3, 5.5). Connects as each MySQL role account created by
db/security/001_roles_and_grants.sql and records which operations are allowed or denied by MySQL itself (not by the Flask app).
A statement counts as DENIED only when MySQL refuses it for privileges (errors 1044, 1142, 1143, 1370, 1227); any other outcome means the
privilege exists. Probes are written so that nothing persists: DML probes touch id=0 (no row) and run in a rolled-back transaction.
Passwords come from the environment, never the command line:  HL_DB_STAFF_PW, HL_DB_MANAGER_PW, HL_DB_ADMIN_PW, HL_APP_PW (a role with no password set is skipped).
Usage: python tools/db_roles_check.py   -> evidence/security/E-SEC-02_db_role_tests.json / .md. Exit code 1 if any case fails."""
import os, sys, json, datetime as dt
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
from dotenv import load_dotenv; load_dotenv(os.path.join(ROOT, '.env'))
import mysql.connector
PRIV = {1044, 1142, 1143, 1370, 1227, 1045}
HOST, PORT, DB = os.getenv('DB_HOST', 'localhost'), int(os.getenv('DB_PORT', '3306')), os.getenv('DB_NAME', 'healthlink')
ACCOUNTS = {'hl_staff': ('hl_db_staff', 'HL_DB_STAFF_PW'), 'hl_manager': ('hl_db_manager', 'HL_DB_MANAGER_PW'), 'hl_admin': ('hl_db_admin', 'HL_DB_ADMIN_PW'), 'hl_app': ('hl_app', 'HL_APP_PW')}
# (role, label, sql, expected)  expected: 'allow' | 'deny'
Z = lambda t, set_: f'UPDATE {t} SET {set_} WHERE id=0'
CASES = [
 ('hl_staff', 'read patients', 'SELECT COUNT(*) FROM patients', 'allow'), ('hl_staff', 'update appointments', Z('appointments', 'status=status'), 'allow'),
 ('hl_staff', 'run completion procedure', "CALL sp_complete_ticket(0, 0, 'n', @v)", 'allow'),
 ('hl_staff', 'read sms log', 'SELECT COUNT(*) FROM sms_outbox', 'deny'), ('hl_staff', 'read users table', 'SELECT COUNT(*) FROM users', 'deny'),
 ('hl_staff', 'delete a visit', 'DELETE FROM visits WHERE id=0', 'deny'), ('hl_staff', 'edit an advisory', Z('advisories', 'title=title'), 'deny'),
 ('hl_staff', 'read audit log detail', 'SELECT action FROM audit_log LIMIT 1', 'deny'), ('hl_staff', 'update audit log', Z('audit_log', 'detail=detail'), 'deny'), ('hl_staff', 'read warehouse fact', 'SELECT COUNT(*) FROM fact_visits', 'deny'),
 ('hl_staff', 'create a table', 'CREATE TABLE zz_probe (id INT)', 'deny'),
 ('hl_manager', 'read sms log', 'SELECT COUNT(*) FROM sms_outbox', 'allow'), ('hl_manager', 'edit an advisory', Z('advisories', 'title=title'), 'allow'),
 ('hl_manager', 'read warehouse fact', 'SELECT COUNT(*) FROM fact_visits', 'allow'), ('hl_manager', 'refresh warehouse', 'DELETE FROM etl_rejects WHERE run_id=0', 'allow'),
 ('hl_manager', 'read users table', 'SELECT COUNT(*) FROM users', 'deny'), ('hl_manager', 'read audit log detail', 'SELECT action FROM audit_log LIMIT 1', 'deny'),
 ('hl_manager', 'delete a patient', 'DELETE FROM patients WHERE id=0', 'deny'), ('hl_manager', 'create a table', 'CREATE TABLE zz_probe (id INT)', 'deny'),
 ('hl_admin', 'read users table', 'SELECT COUNT(*) FROM users', 'allow'), ('hl_admin', 'read audit log', 'SELECT COUNT(*) FROM audit_log', 'allow'),
 ('hl_admin', 'manage centers', Z('centers', 'name=name'), 'allow'), ('hl_admin', 'DDL: create and drop probe table', 'DDL', 'allow'),
 ('hl_admin', 'grant privileges to others', 'GRANT SELECT ON healthlink.patients TO hl_staff', 'deny'),
 ('hl_app', 'normal DML', Z('patients', 'guardian=guardian'), 'allow'), ('hl_app', 'create a table', 'CREATE TABLE zz_probe (id INT)', 'deny'),
 ('hl_app', 'drop a table', 'DROP TABLE zz_probe_missing', 'deny')]
def connect(user, pw): return mysql.connector.connect(host=HOST, port=PORT, user=user, password=pw, database=DB, autocommit=False)
def probe(conn, sql):
    c = conn.cursor(buffered=True)
    try:
        if sql == 'DDL':
            c.execute('CREATE TABLE zz_probe (id INT)'); c.execute('DROP TABLE zz_probe'); return 'allow', ''
        c.execute(sql)
        try: c.fetchall()
        except mysql.connector.Error: pass
        return 'allow', ''
    except mysql.connector.Error as e: return ('deny' if e.errno in PRIV else 'allow'), f'{e.errno}: {e.msg}'[:120]
    finally:
        try: conn.rollback()
        except mysql.connector.Error: pass
        c.close()
results, transport, skipped = [], {}, []
for role, (user, env) in ACCOUNTS.items():
    pw = os.getenv(env)
    if pw is None: skipped.append(f'{role} ({env} not set)'); continue
    try: conn = connect(user, pw)
    except mysql.connector.Error as e: results.append({'role': role, 'case': 'login', 'expected': 'allow', 'actual': 'deny', 'detail': str(e)[:120], 'pass': False}); continue
    c = conn.cursor(); c.execute('SELECT CURRENT_ROLE(), @@version'); cur_role, version = c.fetchone()
    c.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'"); cipher = (c.fetchone() or ('', ''))[1]
    c.execute("SHOW SESSION STATUS LIKE 'Ssl_version'"); tls = (c.fetchone() or ('', ''))[1]; c.close()
    transport[role] = {'account': user, 'active_role': cur_role, 'tls_version': tls or None, 'cipher': cipher or None}
    for r, label, sql, exp in CASES:
        if r != role: continue
        act, detail = probe(conn, sql); results.append({'role': role, 'case': label, 'sql': sql, 'expected': exp, 'actual': act, 'detail': detail, 'pass': act == exp})
    conn.close()
enc = []
if any(os.getenv(v) for _, v in ACCOUNTS.values()):
    admin = os.getenv('HL_DB_ADMIN_PW')
    if admin:
        conn = connect('hl_db_admin', admin); c = conn.cursor()
        c.execute("SELECT COUNT(*), SUM(create_options LIKE %s) FROM information_schema.tables WHERE table_schema=%s AND table_type='BASE TABLE'", ('%ENCRYPTION=%Y%', DB)); n, e = c.fetchone()
        c.execute('SELECT @@require_secure_transport'); rst = c.fetchone()[0]; enc = {'tables': int(n), 'encrypted_tables': int(e or 0), 'require_secure_transport': int(rst)}; conn.close()
out = {'run_at': dt.datetime.now().astimezone().isoformat(timespec='seconds'), 'schema': DB, 'skipped': skipped, 'transport': transport, 'encryption_at_rest': enc, 'cases': results,
       'passed': sum(r['pass'] for r in results), 'failed': sum(not r['pass'] for r in results)}
os.makedirs(os.path.join(ROOT, 'evidence', 'security'), exist_ok=True)
json.dump(out, open(os.path.join(ROOT, 'evidence', 'security', 'E-SEC-02_db_role_tests.json'), 'w', encoding='utf-8'), indent=1)
md = ['# Database role tests (E-SEC-02)', '', f"Run {out['run_at']} on schema `{DB}`. Denied = refused by MySQL for privileges. Skipped: {', '.join(skipped) or 'none'}.", '',
      '| Role | Operation | Expected | Actual | Result | MySQL message |', '|---|---|---|---|---|---|'] + [f"| {r['role']} | {r['case']} | {r['expected']} | {r['actual']} | {'PASS' if r['pass'] else 'FAIL'} | {r['detail']} |" for r in results]
md += ['', '## Transport and storage', '', '| Role | Account | Active role | TLS version | Cipher |', '|---|---|---|---|---|'] + [f"| {k} | {v['account']} | {v['active_role']} | {v['tls_version']} | {v['cipher']} |" for k, v in transport.items()]
if enc: md += ['', f"Tables: {enc['tables']}; encrypted at rest: {enc['encrypted_tables']}; require_secure_transport = {enc['require_secure_transport']}."]
open(os.path.join(ROOT, 'evidence', 'security', 'E-SEC-02_db_role_tests.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n'); print('\n'.join(md)); sys.exit(1 if out['failed'] or not results else 0)
