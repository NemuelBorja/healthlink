# Appendix A — Reproducibility and deployment guide

| Step | Details |
|---|---|
| A1 Prerequisites | Python 3.10+ (tested 3.14.2), MySQL Server 8.4 (tested 8.4.13) with the `mysql` and `mysqldump` client tools, Windows 11 or Linux, no internet needed after `pip install`. Tested on AMD64, see `evidence/performance/E-PERF-01_benchmark.md` for the exact environment. |
| A2 Source | `unzip healthlink.zip && cd hl` (or `git clone <repository URL>`; branch and release tag: `[fill in]`) |
| A3 Configuration | `pip install -r requirements.txt`, then copy `.env.example` to `.env`. Required: `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`. Optional: `MYSQL_BIN_DIR`, `HEALTHLINK_TEST_DB`, `HEALTHLINK_CENTER`, `HEALTHLINK_SECRET`, `HEALTHLINK_SMS_PROVIDER`, `HEALTHLINK_NOSQL`, `HOST`, `PORT`. |
| A4 Database build | As a MySQL admin, create the app user and run the migrations in order: `mysql -u root -p < db/migrations/mysql/001_baseline.sql`, then `002_rbac_audit_integrity.sql`, `003_indexes.sql`, `004_warehouse.sql`, `005_stored_procedures.sql`, then `006_multi_tenant_isolation.sql` (this maps existing records to the first center and adds tenant ownership, role constraints and tenant triggers). Optional database roles: edit the passwords in `db/security/001_roles_and_grants.sql`, run it as root, then set `DB_USER=hl_app` and its password in `.env` (see `docs/SECURITY_CONFIG.md`). Grants and server setting: see the block below the table. Rollback: restore a `ha.backup()` file (A6) taken before migrating. |
| A5 Data seed | Load the reference `services` rows, then create the first Super Admin: `python tools/create_admin.py` (hidden password prompt; or set `HEALTHLINK_ADMIN_PASSWORD` for unattended setup). Seed: `python tools/seed_data.py --reset --yes`. Expected: 5,000 patients, ≈10.5k appointments, ≈10.7k tickets and visits, ≈31.9k SMS rows, 8 inactive synthetic users (`seed_staff01–06`, `seed_mgr01–02` (Center Admin role), random unusable passwords) that handle the visits, and 4 extra centers with modules (seed 2026; see `evidence/database/E-DB-02_data_distribution.json`). `--reset` empties the five data tables first; the users and centers are added with INSERT IGNORE, so re-running is safe. |
| A6 Services | App: `python app.py` → http://127.0.0.1:5000. Backup: `python -c "import ha; print(ha.backup('healthlink', 'backups'))"`. Restore: `ha.restore(<file>, <target schema>, 'healthlink')`. Replica: `ha.replicate('healthlink', 'healthlink_replica')`. Warehouse: `python etl.py` (or the Refresh button on `/s/bi`). NoSQL: automatic, file set by `HEALTHLINK_NOSQL`. |
| A7 Test execution | `python -m pytest tests -v` (39 tests, throw-away schema `hl_dr_test`; the 3 stored-procedure tests skip until migration 005 is applied to the source schema). Database roles and TLS: set `HL_DB_STAFF_PW`, `HL_DB_MANAGER_PW`, `HL_DB_ADMIN_PW`, `HL_APP_PW`, then `python tools/db_roles_check.py`. Everything: `python tools/run_all.py` (pytest, benchmark, DR tests, ETL, NoSQL, in-memory experiment, evidence index). Individual: `python tools/benchmark.py --yes`, `python tools/dr_tests.py`. |
| A8 Cleanup | Stop the app. Submission package: `python tools/clean_package.py --zip ../healthlink_submission.zip` (leaves this folder untouched). Drop scratch schemas: `DROP DATABASE IF EXISTS hl_dr_test, hl_dr_primary, hl_dr_replica;`. Delete `backups/`, `healthlink_events.json`. To remove the app data: `DROP DATABASE healthlink;`. |

Do not commit `.env`, `secret.key`, database files or backups. Use `.env.example` as the safe sample.

## MySQL grants (run once as root, step A4)
```sql
CREATE USER IF NOT EXISTS 'healthlink_user'@'localhost' IDENTIFIED BY '<choose a password>';
GRANT ALL ON healthlink.* TO 'healthlink_user'@'localhost';
GRANT ALL ON `hl\_dr\_%`.* TO 'healthlink_user'@'localhost';   -- scratch schemas for tests and DR tools
SET PERSIST log_bin_trust_function_creators = 1;               -- lets the test schema copy triggers
```
