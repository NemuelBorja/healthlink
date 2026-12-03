"""Run every verification step and rebuild the evidence folder (MySQL). Usage: python tools/run_all.py
Seeds synthetic data only when the schema in .env has fewer than 100 patients (seed_data.py never overwrites existing data without --reset --yes).
benchmark.py needs --yes because it drops and re-creates the 003 indexes on that schema while it measures."""
import os, sys, subprocess, glob
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(ROOT); sys.path.insert(0, ROOT); py = sys.executable
def run(args, log=None):
    r = subprocess.run([py] + args, capture_output=True, text=True); print(('OK  ' if r.returncode == 0 else 'FAIL'), ' '.join(args))
    if r.returncode and not log: print((r.stdout + r.stderr)[-600:])
    if log: os.makedirs(os.path.dirname(log), exist_ok=True); open(log, 'w', encoding='utf-8').write(r.stdout + r.stderr)
    return r.returncode
import database
conn = database.get_db(); cur = conn.cursor(); cur.execute('SELECT COUNT(*) FROM patients'); n_patients = cur.fetchone()[0]; cur.close(); conn.close()
if n_patients < 100: run(['tools/seed_data.py'])
rc = [run(['-m', 'pytest', 'tests', '-v', '-p', 'no:cacheprovider'], 'evidence/tests/E-TEST-01_pytest.log')]
steps = [['tools/benchmark.py', '--yes'], ['tools/dr_tests.py'], ['tools/etl_evidence.py'], ['tools/nosql_demo.py'], ['tools/emerging.py'], ['tools/gen_docs.py']]
if os.environ.get('HL_DB_ADMIN_PW'): steps.append(['tools/db_roles_check.py'])      # needs db/security/001_roles_and_grants.sql applied and the HL_*_PW variables set
steps.append(['tools/tls_check.py'] + (['--url', os.environ['HEALTHLINK_CHECK_URL']] if os.environ.get('HEALTHLINK_CHECK_URL') else []))   # E-SEC-03: reports FAIL honestly until TLS is configured
for step in steps: rc.append(run(step))
idx = ['# Appendix F — Evidence index (generated)', '', '| Evidence ID | File |', '|---|---|']
for f in sorted(glob.glob('evidence/**/*', recursive=True)):
    if os.path.isfile(f): idx.append(f"| {os.path.basename(f).split('_')[0]} | /{f.replace(os.sep, '/')} |")
open('docs/EVIDENCE_INDEX.md', 'w', encoding='utf-8').write('\n'.join(idx) + '\n'); sys.exit(1 if any(rc) else 0)
