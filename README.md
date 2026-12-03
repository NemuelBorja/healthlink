# Healthlink — modular 3S Center system (IT EL 5 final project)

Flask + MySQL 8.4 application for appointments, queue, patient records, SMS outbox, advisories and reports. It is extended with the advanced database components required by the IT EL 5 technical-report template: RBAC and a hash-chained audit log, query optimization, backup/replica/failover, a star-schema warehouse with ETL and a BI dashboard, a NoSQL document store, and an in-memory experiment.

## Quick start
```
pip install -r requirements.txt
copy .env.example .env                      # then fill in DB_USER / DB_PASSWORD (never commit .env)
mysql -u root -p < db/migrations/mysql/001_baseline.sql     # then apply 002, 003, 004, 005 in order
mysql -u root -p < db/migrations/mysql/006_multi_tenant_isolation.sql
mysql -u root -p < db/security/001_roles_and_grants.sql     # optional: DB roles (edit the passwords first)
python tools/create_admin.py                # first Super Admin (hidden password prompt)
python tools/seed_data.py --reset --yes     # ~68k synthetic rows, 8 inactive seed users, 4 extra centers (seed 2026)
python app.py                               # http://127.0.0.1:5000
python -m pytest tests -v                   # 39 tests, run on a throw-away schema
```
Full step-by-step guide: `docs/INSTALL_APPENDIX_A.md`.

## Layout
| Path | Purpose |
|---|---|
| `app.py` | Flask app: public booking/queue, staff workflows, RBAC, audit, BI/NoSQL endpoints |
| `database.py` | MySQL connection pool (autocommit on; explicit transactions via `tx()`) |
| `etl.py` | Operational DB → star-schema warehouse (`dim_*`, `fact_*`), reject log, reconciliation |
| `ha.py` | Backup (mysqldump + SHA-256), restore, snapshot replica, consistency check |
| `nosql_store.py` | TinyDB document store for notification events |
| `db/migrations/mysql/` | `001` baseline, `002` RBAC/audit/triggers, `003` indexes, `004` warehouse, `005` stored procedures |
| `db/security/` | `001_roles_and_grants.sql`: MySQL roles and accounts (staff / manager / admin / app) |
| `tools/` | `create_admin.py`, `seed_data.py`, `benchmark.py`, `dr_tests.py`, `etl_evidence.py`, `nosql_demo.py`, `emerging.py`, `db_roles_check.py`, `gen_docs.py`, `clean_package.py`, `run_all.py` |
| `tests/` | pytest suite (`TC-*` IDs match the report's master test matrix) |
| `evidence/` | Generated evidence files (`E-*` IDs) cited by the report |
| `docs/` | Report inputs: architecture, requirements/traceability, install guide, gap status |

## Multi-tenant roles
- **Super Admin:** platform-wide access; manages centers and assigns Center Admin accounts.
- **Center Admin:** access and staff management limited to the assigned center.
- **Staff:** operational access limited to the assigned center.
- **Public users:** choose an active center before viewing availability or booking; no staff records are exposed.

Apply migration `006_multi_tenant_isolation.sql` before starting the updated app. Legacy records are assigned to the first center returned by the migration. Each center's public pages can be selected with `?center=CENTER_CODE`.

## Accounts
`python tools/create_admin.py` creates the first Super Admin. Create demo Center Admin and Staff accounts from the Staff accounts screen and share their temporary passwords through a secure channel; never put passwords in the repository. Build a clean submission zip with `python tools/clean_package.py --zip ../healthlink_submission.zip`.

## Before writing the report
Read `docs/GAP_STATUS.md`. It lists what is implemented, what is not, and every measured limitation.
