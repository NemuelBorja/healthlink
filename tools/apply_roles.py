"""Apply db/security/001_roles_and_grants.sql with working passwords (so the SQL file never needs editing) and print the HL_*_PW variables
that tools/db_roles_check.py needs. Passwords come from the environment (HL_APP_PW, HL_DB_STAFF_PW, HL_DB_MANAGER_PW, HL_DB_ADMIN_PW) or are
generated at random. Nothing is written to disk. Run as a MySQL administrator:
    python tools/apply_roles.py            (asks for the MySQL admin password; --user root by default)
Then copy the printed lines into your shell and run:  python tools/db_roles_check.py"""
import os, sys, re, secrets, getpass, argparse, subprocess
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import ha                                                   # loads .env, locates the mysql client
ap = argparse.ArgumentParser(); ap.add_argument('--user', default='root'); a = ap.parse_args()
ACC = {'hl_app': ('HL_APP_PW', 'app_password'), 'hl_db_staff': ('HL_DB_STAFF_PW', 'staff_password'),
       'hl_db_manager': ('HL_DB_MANAGER_PW', 'manager_password'), 'hl_db_admin': ('HL_DB_ADMIN_PW', 'admin_password')}
pw = {}
for user, (env, _) in ACC.items():
    v = os.environ.get(env) or secrets.token_urlsafe(18)
    if re.search(r"['\"\\\\;]", v): sys.exit(f'{env} must not contain quotes, backslashes or semicolons')
    pw[user] = v
sql = open(os.path.join(ROOT, 'db', 'security', '001_roles_and_grants.sql'), encoding='utf-8').read()
for user, (_, placeholder) in ACC.items(): sql = sql.replace(f"'{placeholder}'", f"'{pw[user]}'")
sql += '\n' + '\n'.join(f"ALTER USER '{u}'@'localhost' IDENTIFIED BY '{pw[u]}';" for u in ACC) + '\nFLUSH PRIVILEGES;\n'   # re-runs keep passwords in sync
root_pw = getpass.getpass(f'MySQL password for {a.user}: ')
c = ha._cfg(); r = subprocess.run([ha._tool('mysql'), '-h', c['host'], '-P', str(c['port']), '-u', a.user, '--default-character-set=utf8mb4'],
                                  input=sql.encode('utf-8'), env=dict(os.environ, MYSQL_PWD=root_pw), capture_output=True)
if r.returncode: sys.exit('mysql failed: ' + r.stderr.decode('utf-8', 'replace')[-600:])
print('Roles and accounts applied. Set these in the same shell (PowerShell), then run: python tools/db_roles_check.py\n')
for user, (env, _) in ACC.items(): print(f"$env:{env}='{pw[user]}'")
print('\n(bash: replace "$env:NAME=" with "export NAME=".) Passwords are shown once and not saved.')
