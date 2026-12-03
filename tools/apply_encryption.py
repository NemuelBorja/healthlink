"""Encrypt the personal-data tables at rest (InnoDB tablespace encryption), but ONLY if a MySQL keyring is active. Replaces running
db/security/003_encryption_at_rest.sql by hand: without a keyring every ALTER fails with error 3185 ("Can't find master key from keyring"),
and a half-applied run on a server that later loses its keyring would leave tables unreadable.
Usage: python tools/apply_encryption.py [--user root] [--check]      (--check only reports; nothing is changed)
Back up the keyring file separately: without it the encrypted tables cannot be read or restored."""
import os, sys, argparse, getpass
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import ha, mysql.connector
ap = argparse.ArgumentParser(); ap.add_argument('--user', default='root'); ap.add_argument('--check', action='store_true'); a = ap.parse_args()
DB = os.getenv('DB_NAME', 'healthlink'); TABLES = ['patients', 'users', 'sms_outbox', 'appointments', 'tickets', 'visits', 'audit_log']
cfg = ha._cfg(); conn = mysql.connector.connect(host=cfg['host'], port=cfg['port'], user=a.user, password=getpass.getpass(f'MySQL password for {a.user}: '), database=DB); c = conn.cursor()
c.execute('SELECT status_key, status_value FROM performance_schema.keyring_component_status'); st = dict(c.fetchall())
c.execute("SELECT table_name, create_options LIKE '%ENCRYPTION=%Y%' FROM information_schema.tables WHERE table_schema=%s AND table_type='BASE TABLE'", (DB,)); enc = {n.lower(): bool(e) for n, e in c.fetchall()}
print('Keyring status:', st or 'no keyring component loaded'); print('Encrypted tables:', sorted(t for t, e in enc.items() if e) or 'none')
if st.get('Component_status') != 'Active': sys.exit('\nNo active keyring: nothing was changed. Configure component_keyring_file (PowerShell steps are in the header of db/security/003_encryption_at_rest.sql; the keyring file must be outside the MySQL data directory), restart MySQL, and re-run. Until then report encryption at rest as "not implemented".')
if a.check: sys.exit(0)
for t in TABLES:
    if enc.get(t): print(f'{t}: already encrypted'); continue
    c.execute(f"ALTER TABLE `{t}` ENCRYPTION='Y'"); print(f'{t}: encrypted')
print('Done. Re-run tools/db_roles_check.py to record the encrypted-table count in E-SEC-02.')
