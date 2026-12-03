"""Build a clean submission package or list leftovers. Never deletes anything unless you pass --delete --yes.
  python tools/clean_package.py                      # list files that must not be submitted (dry run)
  python tools/clean_package.py --zip ../healthlink_submission.zip   # safe: builds a zip WITHOUT secrets/databases/caches, working folder untouched
  python tools/clean_package.py --legacy             # also treat the old SQLite-era files as leftovers
  python tools/clean_package.py --delete --yes       # remove the leftovers from this folder (irreversible)
Excluded always: .env, secret.key, *.key/*.pem, database files (*.db, -wal, -shm, *.bak), backups/, event store, data/, caches, *.backup, *.sqlite-backup, copies ("* copy.*").
Kept: .env.example. Exit code 1 if a secret-looking file would be packaged (never happens when the exclusion list is intact)."""
import os, sys, fnmatch, argparse, zipfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ap = argparse.ArgumentParser(); ap.add_argument('--zip'); ap.add_argument('--legacy', action='store_true'); ap.add_argument('--delete', action='store_true'); ap.add_argument('--yes', action='store_true'); a = ap.parse_args()
DIR_EXCL = {'__pycache__', '.pytest_cache', '.vscode', '.git', 'backups', 'data', 'node_modules'}
FILE_EXCL = ['.env', 'secret.key', '*.key', '*.pem', '*.db', '*.db-wal', '*.db-shm', '*.db-journal', '*.bak', 'healthlink_events.json', '*.pyc', '*.backup', '*.sqlite-backup', '* copy*']
LEGACY = ['migrate.py', 'tools/migrate_sqlite_to_mysql.py', 'tools/test_mysql.py', 'db/migrations/001_baseline.sql', 'db/migrations/002_rbac_audit_integrity.sql', 'db/migrations/003_indexes.sql']
def rel(p): return os.path.relpath(p, ROOT).replace(os.sep, '/')
def excluded(r):
    if a.legacy and r in LEGACY: return True
    return any(fnmatch.fnmatch(os.path.basename(r), pat) for pat in FILE_EXCL)
keep, drop = [], []
for d, dirs, files in os.walk(ROOT):
    for x in list(dirs):
        if x in DIR_EXCL: dirs.remove(x); drop.append(rel(os.path.join(d, x)) + '/')
    for f in files:
        r = rel(os.path.join(d, f)); (drop if excluded(r) else keep).append(r)
keep = [k for k in keep if k != '.env.example'] + (['.env.example'] if os.path.exists(os.path.join(ROOT, '.env.example')) else [])
if os.path.exists(os.path.join(ROOT, '.env.example')): drop = [x for x in drop if x != '.env.example']
print(f'{len(keep)} files would be packaged; {len(drop)} items excluded:'); [print('  -', x) for x in sorted(drop)]
if any(excluded(k) and k != '.env.example' for k in keep): sys.exit('A secret-looking file is in the package list.')
if a.zip:
    out = os.path.abspath(a.zip)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for k in sorted(keep):
            if os.path.abspath(os.path.join(ROOT, k)) != out: z.write(os.path.join(ROOT, k), 'hl/' + k)
    print('Wrote', out)
if a.delete:
    if not a.yes: sys.exit('--delete is irreversible: re-run with --delete --yes to confirm.')
    import shutil
    for x in drop:
        p = os.path.join(ROOT, x.rstrip('/'))
        if os.path.isdir(p): shutil.rmtree(p)
        elif os.path.exists(p): os.remove(p)
    print('Deleted', len(drop), 'items.')
