"""Generate synthetic operational data (no real persons) into MySQL.
Usage: python tools/seed_data.py [--db SCHEMA] [--patients N] [--days N] [--reset --yes]
Targets DB_NAME from .env unless --db is given. Requires the schema (migrations 001-004) plus services and at least one user.
--reset EMPTIES patients, appointments, tickets, visits and sms_outbox first (destructive) and needs --yes."""
import os, sys, json, random, argparse, datetime as dt
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
ap = argparse.ArgumentParser(); ap.add_argument('--db', default=None, help='MySQL schema name (default: DB_NAME from .env)'); ap.add_argument('--patients', type=int, default=5000)
ap.add_argument('--days', type=int, default=180); ap.add_argument('--reset', action='store_true'); ap.add_argument('--yes', action='store_true'); a = ap.parse_args()
if a.db: os.environ['DB_NAME'] = a.db            # must be set before database is imported (load_dotenv does not override it)
import database
conn = database.get_db(); c = conn.cursor(dictionary=True); cur = conn.cursor()
def one(sql, p=()): cur.execute(sql, p); return cur.fetchone()[0]
print('Target MySQL database:', one('SELECT DATABASE()'))
if a.reset:
    if not a.yes: sys.exit('--reset deletes all patients, appointments, tickets, visits and sms_outbox rows in that database. Re-run with --reset --yes to confirm.')
    cur.execute('SET FOREIGN_KEY_CHECKS=0')
    for t in ('sms_outbox', 'visits', 'tickets', 'appointments', 'patients'): cur.execute(f'TRUNCATE TABLE {t}')
    cur.execute('SET FOREIGN_KEY_CHECKS=1'); conn.commit()
rng = random.Random(2026)
FIRST = 'Juan Maria Jose Ana Pedro Luz Ramon Rosa Carlo Liza Mark Grace Paolo Joy Noel Cora Ben Tess Rico Mia Dino Elena Allan Nina'.split()
LAST = 'Reyes Santos Cruz Bautista Garcia Mendoza Torres Flores Ramos Aquino Castro Rivera Navarro Villanueva Domingo Salazar Pascual Soriano'.split()
BRGY = ['Paso de Blas', 'Karuhatan', 'Marulas', 'Malinta', 'Ugong', 'Gen. T. de Leon', 'Canumay West', 'Maysan', 'Parada', 'Dalandanan']
BW = [30, 14, 12, 10, 9, 8, 6, 4, 4, 3]
if one('SELECT COUNT(*) FROM patients') > 100: sys.exit('database already has patients; use --reset --yes to replace them')
c.execute('SELECT * FROM services'); svcs = c.fetchall()
if not svcs: sys.exit('services table is empty: load services first (they are not created by this script)')
tenant_id = one('SELECT MIN(id) FROM centers')
if tenant_id is None: sys.exit('centers table is empty; create a health center first')
cur.execute('SET @healthlink_tenant_id=%s, @healthlink_super=0', (tenant_id,))
uid = one('SELECT MIN(id) FROM users')
def rows(sql): cur.execute(sql); return cur.fetchall()
if uid is None: sys.exit('users table is empty: create an admin user first')
# Synthetic staff so visits are handled by several distinct users. Accounts are INACTIVE with an unknowable random password (cannot log in); re-run safe (INSERT IGNORE).
import secrets
from werkzeug.security import generate_password_hash
hrng = random.Random(7)                                # separate generator: keeps every other seeded value identical to earlier runs
SEED_USERS = [(f'seed_staff{i:02d}', f'Seed Staff {i:02d}', 'staff') for i in range(1, 7)] + [(f'seed_mgr{i:02d}', f'Seed Center Admin {i:02d}', 'center_admin') for i in range(1, 3)]
for u_name, u_full, u_role in SEED_USERS: cur.execute('INSERT IGNORE INTO users(username,password_hash,full_name,role,center_id,active) VALUES(%s,%s,%s,%s,%s,0)', (u_name, generate_password_hash(secrets.token_urlsafe(24)), u_full, u_role, tenant_id))
conn.commit()
handlers = [r[0] for r in rows("SELECT id FROM users WHERE username LIKE 'seed\\_staff%' ORDER BY id")]
if not handlers: sys.exit('no seed staff accounts were created')
wmean = {'GC': 25, 'IM': 15, 'PN': 30, 'FP': 18}; sw = {'GC': .45, 'IM': .20, 'PN': .15, 'FP': .20}
end = dt.date.today() - dt.timedelta(days=1); start = end - dt.timedelta(days=a.days - 1)
def hm(m): return f'{m // 60:02d}:{m % 60:02d}'
def slots(s):
    o = int(s['open_time'][:2]) * 60 + int(s['open_time'][3:]); cl = int(s['close_time'][:2]) * 60 + int(s['close_time'][3:]); return [hm(x) for x in range(o, cl, s['slot_minutes'])]
conn.start_transaction() if not conn.in_transaction else None
seen = set(); pats = []
while len(pats) < a.patients:
    nm = f'{rng.choice(FIRST)} {chr(65 + rng.randrange(26))}. {rng.choice(LAST)}'; bd = (dt.date(1940, 1, 1) + dt.timedelta(days=rng.randrange(0, 365 * 84))).isoformat()
    if (nm, bd) in seen: continue
    seen.add((nm, bd)); i = len(pats) + 1; cr = (start + dt.timedelta(days=rng.randrange(a.days))).isoformat() + ' 08:00:00'
    pats.append((f'HL-{i:05d}', nm, bd, rng.choices(['F', 'M'], [.56, .44])[0], rng.choices(BRGY, BW)[0], '09' + ''.join(rng.choice('0123456789') for _ in range(9)), None, cr))
cur.executemany('INSERT INTO patients(id,patient_no,full_name,birthdate,sex,barangay,mobile,guardian,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)', [(i + 1,) + p for i, p in enumerate(pats)])
appts = []; tickets = []; visits = []; sms = []; seq = {}; used = {}; nap = 0; ntk = 0; nvs = 0; ap_id = 0; tk_id = 0
def pick(): return 1 + int(a.patients * rng.random() ** 1.6)
for n in range(a.days):
    day = start + dt.timedelta(days=n); ds = day.isoformat(); wd = day.weekday(); target = 95 if wd < 5 else 20 if wd == 5 else 6
    mult = 1.3 if wd == 0 else 1.0
    for _ in range(target):
        s = rng.choices(svcs, [sw[x['code']] for x in svcs])[0]; sl = rng.choice(slots(s)); key = (s['id'], ds, sl)
        if used.get(key, 0) >= s['capacity_per_slot']: continue
        pid = pick()
        if (pid, s['id'], ds) in used: continue
        used[key] = used.get(key, 0) + 1; used[(pid, s['id'], ds)] = 1
        r = rng.random(); st = 'completed' if r < .72 else 'no_show' if r < .85 else 'cancelled'; ap_id += 1
        cr = (day - dt.timedelta(days=rng.randrange(1, 6))).isoformat() + ' 09:00:00'
        appts.append((ap_id, f'AP-{ap_id:06X}', pid, s['id'], ds, sl, st, cr)); sms.append((pid, 'booking_confirmation', cr))
        if st == 'completed': tickets.append((s, pid, ds, sl, ap_id, mult))
    for _ in range(int(target * .25)):
        s = rng.choices(svcs, [sw[x['code']] for x in svcs])[0]; o = int(s['open_time'][:2]) * 60
        tickets.append((s, pick(), ds, hm(o + rng.randrange(0, 200)), None, mult))
cur.executemany('INSERT INTO appointments(id,ref,patient_id,service_id,`day`,slot,status,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)', appts)
tk_rows = []; vs_rows = []; tid = 0
for s, pid, ds, tm, apid, mult in sorted(tickets, key=lambda x: (x[2], x[3])):
    k = (s['id'], ds); seq[k] = seq.get(k, 0) + 1; tid += 1; code = f"{s['code']}-{seq[k]:03d}"
    t0 = dt.datetime.fromisoformat(f'{ds} {tm}:00'); called = t0 + dt.timedelta(minutes=2 + rng.expovariate(1 / (wmean[s['code']] * mult))); fin = called + dt.timedelta(minutes=rng.uniform(6, 25))
    f = '%Y-%m-%d %H:%M:%S'; tk_rows.append((tid, code, s['id'], ds, seq[k], pid, apid, 'done', f'C{rng.randint(1, 3)}', t0.strftime(f), called.strftime(f), fin.strftime(f)))
    vs_rows.append((pid, s['id'], ds, tid, hrng.choice(handlers), rng.choice([None, None, 'Routine', 'Advised follow-up'])))
    sms.append((pid, 'queue_number', t0.strftime(f))); sms.append((pid, 'queue_call', called.strftime(f)))
cur.executemany('INSERT INTO tickets(id,code,service_id,`day`,seq,patient_id,appointment_id,status,counter,created_at,called_at,finished_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)', tk_rows)
cur.executemany('INSERT INTO visits(patient_id,service_id,`day`,ticket_id,handled_by,remarks) VALUES(%s,%s,%s,%s,%s,%s)', vs_rows)
mob = {i + 1: p[5] for i, p in enumerate(pats)}
cur.executemany('INSERT INTO sms_outbox(patient_id,mobile,event,message,status,created_at) VALUES(%s,%s,%s,%s,%s,%s)', [(p, mob[p], e, f'Healthlink: synthetic {e}', 'simulated', t) for p, e, t in sms])
EXTRA_CENTERS = [('KRH-HC', 'Karuhatan Health Center', 'Karuhatan'), ('MRL-HC', 'Marulas Health Center', 'Marulas'), ('MLN-HC', 'Malinta Health Center', 'Malinta'), ('UGG-HC', 'Ugong Health Center', 'Ugong')]
cur.execute('SELECT id FROM module_catalog WHERE active=1 ORDER BY id'); mods = [r[0] for r in cur.fetchall()]; deps = {}
cur.execute('SELECT module_id, depends_on FROM module_dependencies')
for m, d_ in cur.fetchall(): deps.setdefault(m, set()).add(d_)
for code, name, brgy in EXTRA_CENTERS:
    cur.execute('INSERT IGNORE INTO centers(code,name,barangay,address,contact,operating_hours,status,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)', (code, name, brgy, f'{brgy}, Valenzuela City', '', '08:00–17:00', 'active', '2026-01-01 08:00:00'))
    if cur.rowcount == 0 or not mods: continue                                 # center already exists (re-run) or no module catalog
    cid = cur.lastrowid
    cur.execute('SET @healthlink_tenant_id=%s, @healthlink_super=0', (cid,))
    cur.execute('''INSERT INTO services
        (tenant_id, code, name, open_time, close_time, slot_minutes, capacity_per_slot, active)
        SELECT %s, code, name, open_time, close_time, slot_minutes, capacity_per_slot, active
        FROM services WHERE tenant_id=%s''', (cid, tenant_id))
    cur.execute('SET @healthlink_tenant_id=%s, @healthlink_super=0', (tenant_id,))
    chosen = set(hrng.sample(mods, min(len(mods), hrng.randint(2, 5))))
    while True:                                                                # add required modules so dependency rules (FR-05) hold
        need = {d_ for m in chosen for d_ in deps.get(m, ())} - chosen
        if not need: break
        chosen |= need
    for m in sorted(chosen): cur.execute("INSERT INTO center_modules(center_id,module_id,status,config,installed_at) VALUES(%s,%s,'installed','{}',%s)", (cid, m, '2026-01-01 08:00:00'))
conn.commit()
dist = {'seed': 2026, 'date_range': [start.isoformat(), end.isoformat()], 'synthetic': True}
for t in ('patients', 'appointments', 'tickets', 'visits', 'sms_outbox', 'services', 'users', 'centers'): dist[t] = one(f'SELECT COUNT(*) FROM {t}')
dist['total_operational_rows'] = sum(dist[t] for t in ('patients', 'appointments', 'tickets', 'visits', 'sms_outbox'))
dist['appointments_by_status'] = dict(rows('SELECT status,COUNT(*) FROM appointments GROUP BY status'))
dist['visits_by_service'] = dict(rows('SELECT s.name,COUNT(*) FROM visits v JOIN services s ON s.id=v.service_id GROUP BY s.name'))
dist['visits_by_weekday'] = {str(d): n for d, n in rows('SELECT DAYOFWEEK(`day`)-1 d,COUNT(*) FROM visits GROUP BY d')}
dist['patients_by_barangay'] = dict(rows('SELECT barangay,COUNT(*) FROM patients GROUP BY barangay ORDER BY 2 DESC'))
dist['patients_by_sex'] = dict(rows('SELECT sex,COUNT(*) FROM patients GROUP BY sex'))
dist['distinct_handlers'] = one('SELECT COUNT(DISTINCT handled_by) FROM visits')
dist['distinct_days_with_visits'] = one('SELECT COUNT(DISTINCT `day`) FROM visits')
dist['visits_per_patient_max'] = one('SELECT MAX(n) FROM (SELECT COUNT(*) n FROM visits GROUP BY patient_id) t')
os.makedirs(os.path.join(ROOT, 'evidence', 'database'), exist_ok=True)
json.dump(dist, open(os.path.join(ROOT, 'evidence', 'database', 'E-DB-02_data_distribution.json'), 'w', encoding='utf-8'), indent=1, default=str)
print(json.dumps(dist, indent=1, default=str))

conn.close()
