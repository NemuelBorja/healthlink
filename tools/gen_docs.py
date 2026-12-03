"""Generate Appendix B (data dictionary), the entity register and the Mermaid ERDs from the live MySQL schema (information_schema).
Output: docs/APPENDIX_B_DATA_DICTIONARY.md, docs/ENTITY_REGISTER.md, evidence/database/E-DB-01_ERD.mmd, evidence/database/E-DW-01_star_schema.mmd.
Read-only. Usage: python tools/gen_docs.py [--db SCHEMA]. Add business descriptions with COLUMN COMMENTs in the DDL; they appear in the last column."""
import os, sys, argparse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
ap = argparse.ArgumentParser(); ap.add_argument('--db', default=None); a = ap.parse_args()
if a.db: os.environ['DB_NAME'] = a.db
import database
conn = database.get_db(); c = conn.cursor()
def rows(sql, p=()): c.execute(sql, p); return c.fetchall()
schema = rows('SELECT DATABASE()')[0][0]
WH = lambda t: t.startswith(('dim_', 'fact_', 'etl_'))                     # warehouse / ETL bookkeeping tables share the schema
tables = [r[0] for r in rows("SELECT table_name FROM information_schema.tables WHERE table_schema=%s AND table_type='BASE TABLE' ORDER BY table_name", (schema,))]
cols = {}
for t, n, typ, dtype, nul, key, dflt, extra, cm in rows("SELECT table_name,column_name,column_type,data_type,is_nullable,column_key,column_default,extra,column_comment FROM information_schema.columns WHERE table_schema=%s ORDER BY table_name,ordinal_position", (schema,)):
    cols.setdefault(t, []).append(dict(name=n, type=typ, dtype=dtype, null=nul == 'YES', key=key, default=dflt, extra=extra or '', comment=cm or ''))
fks = {}                                                                     # table -> [(column, ref_table, ref_column)]
for t, col, rt, rc in rows("SELECT table_name,column_name,referenced_table_name,referenced_column_name FROM information_schema.key_column_usage WHERE table_schema=%s AND referenced_table_name IS NOT NULL ORDER BY table_name,constraint_name,ordinal_position", (schema,)): fks.setdefault(t, []).append((col, rt, rc))
checks = {}
for t, name, clause in rows("SELECT tc.table_name,cc.constraint_name,cc.check_clause FROM information_schema.table_constraints tc JOIN information_schema.check_constraints cc ON cc.constraint_schema=tc.constraint_schema AND cc.constraint_name=tc.constraint_name WHERE tc.table_schema=%s AND tc.constraint_type='CHECK' ORDER BY 1,2", (schema,)): checks.setdefault(t, []).append((name, clause))
uniq = {}                                                                    # table -> set of columns in single-column UNIQUE indexes
for t, idx, n in rows("SELECT table_name,index_name,COUNT(*) FROM information_schema.statistics WHERE table_schema=%s AND non_unique=0 AND index_name<>'PRIMARY' GROUP BY table_name,index_name", (schema,)):
    for (col,) in rows('SELECT column_name FROM information_schema.statistics WHERE table_schema=%s AND table_name=%s AND index_name=%s ORDER BY seq_in_index', (schema, t, idx)):
        uniq.setdefault(t, {}).setdefault(idx, []).append(col)
def esc(x): return str(x).replace('|', '\\|').replace('\n', ' ')

def dictionary(title, ts):
    out = [f'## {title}', '', '| Table | Column | Type | Null? | Key / constraint | Description |', '|---|---|---|---|---|---|']
    for t in ts:
        fk = {col: f'FK → {rt}.{rc}' for col, rt, rc in fks.get(t, [])}
        single = {cl[0] for cl in uniq.get(t, {}).values() if len(cl) == 1}
        for col in cols[t]:
            key = ', '.join(x for x in ['PK' if col['key'] == 'PRI' else '', fk.get(col['name'], ''), 'UNIQUE' if col['name'] in single else '', 'AUTO_INCREMENT' if 'auto_increment' in col['extra'] else '',
                                        f"default {col['default']}" if col['default'] is not None else ''] if x)
            out.append(f"| {t} | {col['name']} | {esc(col['type'])} | {'Yes' if col['null'] else 'No'} | {esc(key)} | {esc(col['comment'])} |")
    comp = [(t, i, cl) for t in ts for i, cl in uniq.get(t, {}).items() if len(cl) > 1]
    if comp or any(t in checks for t in ts):
        out += ['', 'Composite UNIQUE keys and CHECK constraints:', '', '| Table | Constraint | Definition |', '|---|---|---|']
        out += [f"| {t} | {i} | UNIQUE ({', '.join(cl)}) |" for t, i, cl in comp]
        out += [f"| {t} | {n} | CHECK {esc(cl)} |" for t in ts for n, cl in checks.get(t, [])]
    return out
ops = [t for t in tables if not WH(t) and t != 'schema_migrations']; wh = [t for t in tables if WH(t)]
nosql = ['## NoSQL collection `notification_events` (TinyDB document store)', '', '| Field | Type | Description |', '|---|---|---|', '| event | string | booking_confirmation, queue_number, queue_call, ... |',
         '| patient_id | integer | reference to patients.id (logical, not enforced) |', '| mobile_last4 | string | masked mobile number |', '| message_len | integer | length of the SMS text |',
         '| status | string | simulated / queued / sent / failed |', '| payload | object | event-specific fields (e.g. ref, service, day, slot or code, counter) |', '| created_at | ISO datetime | creation time |']
os.makedirs(os.path.join(ROOT, 'docs'), exist_ok=True); os.makedirs(os.path.join(ROOT, 'evidence', 'database'), exist_ok=True)
ver = rows('SELECT VERSION()')[0][0]
open(os.path.join(ROOT, 'docs', 'APPENDIX_B_DATA_DICTIONARY.md'), 'w', encoding='utf-8').write(
    f'# Appendix B. Complete Data Dictionary\n\nGenerated from the live schema `{schema}` (MySQL {ver}) by tools/gen_docs.py. Add business descriptions as column comments in the DDL, then regenerate.\n\n'
    + '\n'.join(dictionary('Operational database (migrations 001–003)', ops)) + '\n\n' + '\n'.join(dictionary('Data warehouse and ETL tables (migration 004)', wh)) + '\n\n' + '\n'.join(nosql) + '\n')

def erd(ts):
    ts = set(ts); out = ['erDiagram']
    for t in sorted(ts):
        for col, rt, rc in fks.get(t, []):
            if rt in ts: out.append(f'    {rt} ||--o{{ {t} : "{col}"')
    for t in sorted(ts):
        out.append(f'    {t} {{'); out += [f"        {col['dtype']} {col['name']}{' PK' if col['key'] == 'PRI' else ''}" for col in cols[t]]; out.append('    }')
    return '\n'.join(out) + '\n'
open(os.path.join(ROOT, 'evidence', 'database', 'E-DB-01_ERD.mmd'), 'w').write(erd(ops))
open(os.path.join(ROOT, 'evidence', 'database', 'E-DW-01_star_schema.mmd'), 'w').write(erd([t for t in wh if t.startswith(('dim_', 'fact_'))]))

def pk(t): return ', '.join(col['name'] for col in cols[t] if col['key'] == 'PRI')
reg = ['# Entity register (Section 3.2)', '', f'Row counts from schema `{schema}` at generation time (exact COUNT(*)).', '', '| Table | Primary key | Foreign keys | Rows |', '|---|---|---|---|']
for t in ops + wh:
    n = rows(f'SELECT COUNT(*) FROM `{t}`')[0][0]; fk = ', '.join(f'{col}→{rt}' for col, rt, _ in fks.get(t, [])) or '-'
    reg.append(f'| {t} | {pk(t)} | {fk} | {n} |')
open(os.path.join(ROOT, 'docs', 'ENTITY_REGISTER.md'), 'w', encoding='utf-8').write('\n'.join(reg) + '\n')
tr = [r[0] for r in rows('SELECT trigger_name FROM information_schema.triggers WHERE trigger_schema=%s ORDER BY 1', (schema,))]
vw = [r[0] for r in rows('SELECT table_name FROM information_schema.views WHERE table_schema=%s ORDER BY 1', (schema,))]
ix = rows("SELECT COUNT(DISTINCT table_name,index_name) FROM information_schema.statistics WHERE table_schema=%s AND index_name<>'PRIMARY'", (schema,))[0][0]
print(len(ops), 'operational tables;', len(wh), 'warehouse/ETL tables; triggers', tr, 'views', vw, 'secondary indexes', ix)
conn.close()
