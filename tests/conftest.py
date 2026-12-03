"""MySQL test harness. Builds a throw-away schema (default hl_dr_test) as a copy of the real schema's structure + reference rows
(services, centers, modules), points the app at it, and drops it afterwards. The real schema is only read (mysqldump).
Needs: mysql/mysqldump on PATH (or MYSQL_BIN_DIR), and CREATE/ALL rights on the test schema, e.g. as root:
  GRANT ALL ON `hl\\_dr\\_%`.* TO 'healthlink_user'@'localhost';   and   SET PERSIST log_bin_trust_function_creators = 1;
Override the name with HEALTHLINK_TEST_DB; keep it afterwards with HEALTHLINK_KEEP_TEST_DB=1."""
import os, sys, tempfile, pytest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import ha                                                   # loads .env
from werkzeug.security import generate_password_hash
SRC_DB = os.environ.get('DB_NAME'); TEST_DB = os.environ.get('HEALTHLINK_TEST_DB', 'hl_dr_test')
if not SRC_DB: pytest.exit('DB_NAME is missing from .env', 2)
if TEST_DB == SRC_DB: pytest.exit('HEALTHLINK_TEST_DB must differ from DB_NAME', 2)
REF_TABLES = ('centers', 'module_catalog', 'module_dependencies', 'center_modules', 'services')
PW = {'admin': 'Admin-Test-Passw0rd', 'manager1': 'manager-pass-123', 'staff1': 'staff-pass-1234'}
try:
    ha.clone_schema(SRC_DB, TEST_DB, REF_TABLES)
    _c = ha.connect(TEST_DB); _k = _c.cursor()
    _k.execute("INSERT INTO users(username,password_hash,full_name,role,active) VALUES('admin',%s,'Test Admin','admin',1)", (generate_password_hash(PW['admin']),)); _c.commit(); _k.close(); _c.close()
except Exception as e: pytest.exit(f'Could not build test schema {TEST_DB} from {SRC_DB}: {e}', 2)
D = tempfile.mkdtemp(prefix='hl_test_')
os.environ.update(DB_NAME=TEST_DB, HEALTHLINK_NOSQL=f'{D}/ev.json', HEALTHLINK_ADMIN_PASSWORD=PW['admin'])      # must be set before app/database are imported
import app as A
H = {'X-Requested-With': 'healthlink'}
def client(user=None):
    c = A.app.test_client()
    if user: assert c.post('/api/login', json={'username': user, 'password': PW[user]}, headers=H).status_code == 200
    return c
def P(c, url, j=None): return c.post(url, json=j or {}, headers=H)
def sql(q, a=()):
    c = ha.connect(TEST_DB); k = c.cursor()
    try: k.execute(q.replace('?', '%s'), a); return k.fetchall()
    finally: k.close(); c.close()
class Raw:
    """Autocommit connection straight to the test schema (bypasses the application, so DB-level rules can be tested)."""
    def __init__(self): self.c = ha.connect(TEST_DB); self.c.autocommit = True; self.cur = self.c.cursor(); self.cur.execute('SET SESSION lock_wait_timeout=15')   # fail fast instead of hanging on a leaked lock
    def execute(self, q, a=()): self.cur.execute(q.replace('?', '%s'), a); return self.cur
    def close(self): self.cur.close(); self.c.close()
def raw(): return Raw()
def mkpat(c, n):
    c.execute("INSERT INTO patients(patient_no,full_name,birthdate,mobile,created_at) VALUES(?,?,?,?,?)", (f'T{n}', f'Raw Patient {n}', '1990-01-01', '09170000000', 'n')); return c.cur.lastrowid
@pytest.fixture(scope='session', autouse=True)
def accounts():
    a = client('admin')
    for u, role in (('manager1', 'manager'), ('staff1', 'staff')): assert P(a, '/api/users', {'username': u, 'password': PW[u], 'full_name': u.title(), 'role': role}).status_code in (200, 201)
    yield
    if not os.environ.get('HEALTHLINK_KEEP_TEST_DB'):
        try: ha.drop_schema(TEST_DB)
        except Exception as e: print('WARNING: could not drop test schema', TEST_DB, e)
