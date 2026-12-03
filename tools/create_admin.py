"""First-run setup: create the first administrator account (the app has no built-in default account).
Usage: python tools/create_admin.py [--username admin] [--full-name "System Administrator"]
The password is read from a hidden prompt, or from HEALTHLINK_ADMIN_PASSWORD for unattended setup. It is hashed before it is stored and never printed.
Refuses to run when an active admin already exists (use the Staff accounts screen after that)."""
import os, sys, re, argparse, getpass
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
from werkzeug.security import generate_password_hash
ap = argparse.ArgumentParser(); ap.add_argument('--username', default='admin'); ap.add_argument('--full-name', default='System Administrator'); a = ap.parse_args()
if not re.fullmatch(r'[a-z0-9._-]{3,30}', a.username): sys.exit('Username: 3-30 lowercase letters, numbers, dot, dash, underscore.')
import database
conn = database.get_db(); cur = conn.cursor()
try:
    cur.execute("SELECT COUNT(*) FROM users WHERE role='super_admin' AND active=1")
    if cur.fetchone()[0]: sys.exit('An active Super Admin account already exists. Nothing changed.')
    pw = os.environ.get('HEALTHLINK_ADMIN_PASSWORD') or getpass.getpass('Admin password (min 10 characters): ')
    if not os.environ.get('HEALTHLINK_ADMIN_PASSWORD') and pw != getpass.getpass('Repeat password: '): sys.exit('Passwords do not match.')
    if len(pw) < 10: sys.exit('Password must be at least 10 characters.')
    cur.execute("INSERT INTO users(username,password_hash,full_name,role,center_id,active) VALUES(%s,%s,%s,'super_admin',NULL,1)", (a.username, generate_password_hash(pw), a.full_name))
    conn.commit(); print(f"Created Super Admin '{a.username}'. Sign in at the app and create staff accounts from the Staff accounts screen.")
finally: cur.close(); conn.close()
