"""Transport-encryption evidence (template 5.1, 5.3): E-SEC-03. Records, with a measured result for each, whether
  TLS-01  the app's own MySQL connection is encrypted (negotiated protocol and cipher),
  TLS-02  the app verifies the MySQL server certificate (DB_SSL_CA set; otherwise TLS is encrypted but the server is not authenticated),
  TLS-03  MySQL refuses an unencrypted login with the app account (ssl_disabled connection attempt),
  TLS-04  the browser <-> app link is HTTPS and answers with Strict-Transport-Security (needs --url).
Usage: python tools/tls_check.py [--url https://127.0.0.1:5000] [--cafile certs/healthlink.crt.pem]  -> evidence/security/E-SEC-03_tls_check.json / .md
PASS / FAIL / NOT TESTED are reported as measured; the exit code is 1 if any check FAILS. Reads only; changes nothing."""
import os, sys, json, ssl, argparse, http.client, urllib.parse, datetime as dt
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
ap = argparse.ArgumentParser(); ap.add_argument('--url'); ap.add_argument('--cafile', default=os.path.join(ROOT, 'certs', 'healthlink.crt.pem')); a = ap.parse_args()
import database, mysql.connector
res = []
def add(i, what, status, detail): res.append({'id': i, 'check': what, 'status': status, 'detail': detail})
try:
    conn = database.get_db(); c = conn.cursor()
    c.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'"); cipher = (c.fetchone() or ('', ''))[1]
    c.execute("SHOW SESSION STATUS LIKE 'Ssl_version'"); ver = (c.fetchone() or ('', ''))[1]
    c.execute('SELECT @@version, @@require_secure_transport'); mysql_version, rst = c.fetchone(); c.close(); conn.close()
    add('TLS-01', 'App to MySQL connection is encrypted', 'PASS' if cipher else 'FAIL', f'{ver or "no TLS"} / {cipher or "no cipher"} (MySQL {mysql_version})')
except Exception as e: add('TLS-01', 'App to MySQL connection is encrypted', 'FAIL', f'could not connect: {e}'); rst = None
ca = os.getenv('DB_SSL_CA')
add('TLS-02', 'App verifies the MySQL server certificate', 'PASS' if ca and os.path.isfile(ca) else 'FAIL', f'DB_SSL_CA={ca}' if ca else 'DB_SSL_CA is not set: traffic is encrypted but the server identity is not verified')
try:
    mysql.connector.connect(host=os.getenv('DB_HOST', 'localhost'), port=int(os.getenv('DB_PORT', '3306')), user=os.getenv('DB_USER'), password=os.getenv('DB_PASSWORD'), database=os.getenv('DB_NAME'), ssl_disabled=True).close()
    add('TLS-03', 'MySQL refuses an unencrypted login', 'FAIL', f'an unencrypted connection was accepted (require_secure_transport={rst}); apply db/security/002_require_tls.sql')
except mysql.connector.Error as e: add('TLS-03', 'MySQL refuses an unencrypted login', 'PASS', f'refused: {e.errno} {str(e.msg)[:80]} (require_secure_transport={rst})')
if not a.url: add('TLS-04', 'Browser to app link is HTTPS with HSTS', 'NOT TESTED', 'start the app with HEALTHLINK_TLS_CERT/KEY and re-run with --url https://127.0.0.1:5000')
else:
    u = urllib.parse.urlparse(a.url)
    if u.scheme != 'https': add('TLS-04', 'Browser to app link is HTTPS with HSTS', 'FAIL', f'{a.url} is not an https URL')
    else:
        try:
            ctx = ssl.create_default_context(); os.path.isfile(a.cafile) and ctx.load_verify_locations(a.cafile)
            h = http.client.HTTPSConnection(u.hostname, u.port or 443, context=ctx, timeout=10); h.request('GET', '/'); r = h.getresponse(); hsts = r.getheader('Strict-Transport-Security'); tls = h.sock.version(); cp = h.sock.cipher()[0]; h.close()
            add('TLS-04', 'Browser to app link is HTTPS with HSTS', 'PASS' if hsts and r.status < 400 else 'FAIL', f'{tls} / {cp}; certificate verified against {os.path.basename(a.cafile)}; HTTP {r.status}; HSTS: {hsts or "missing"}')
        except Exception as e: add('TLS-04', 'Browser to app link is HTTPS with HSTS', 'FAIL', str(e)[:160])
out = {'run_at': dt.datetime.now().astimezone().isoformat(timespec='seconds'), 'schema': os.getenv('DB_NAME'), 'checks': res}
d = os.path.join(ROOT, 'evidence', 'security'); os.makedirs(d, exist_ok=True)
json.dump(out, open(os.path.join(d, 'E-SEC-03_tls_check.json'), 'w', encoding='utf-8'), indent=1)
md = ['# Transport encryption check (E-SEC-03)', '', f"Run {out['run_at']}. Measured by `tools/tls_check.py`; NOT TESTED means the check was not run.", '', '| ID | Check | Status | Detail |', '|---|---|---|---|'] + [f"| {r['id']} | {r['check']} | {r['status']} | {r['detail']} |" for r in res]
open(os.path.join(d, 'E-SEC-03_tls_check.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n'); print('\n'.join(md)); sys.exit(1 if any(r['status'] == 'FAIL' for r in res) else 0)
