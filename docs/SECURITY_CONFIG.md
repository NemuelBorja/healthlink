# Security configuration and status (Sections 5.1 – 5.6 inputs)
Status is stated as tested, configured but untested, or not implemented. Nothing here is claimed without a test or a configuration file.

## 5.2 Role-based access control (two layers)
| Layer | Mechanism | Where | Verification |
|---|---|---|---|
| Application | `ROLE_PERMS` (admin `*`, manager ops/advisory/sms/reports/bi, staff ops); denied calls return 403 and are audited | `app.py` | TC-SEC-01, TC-SEC-01b (pytest) |
| Database | MySQL roles `hl_staff`, `hl_manager` (inherits staff), `hl_admin`, and the application account role `hl_app` | `db/security/001_roles_and_grants.sql` | `python tools/db_roles_check.py` → `evidence/security/E-SEC-02_db_role_tests.*` |

Database role matrix (what MySQL itself enforces for the `hl_db_*` accounts):

| Role | Read | Create / update | Delete / approve | Administrative |
|---|---|---|---|---|
| hl_staff | services, availability, advisories, patients, appointments, tickets, visits; audit_log (id, row_hash only) | patients, appointments, tickets, visits; INSERT sms_outbox and audit_log; EXECUTE both procedures | none | none |
| hl_manager | staff reads + sms_outbox, views, warehouse tables, centers | staff writes + advisories, availability, warehouse/ETL tables | DELETE on warehouse/ETL tables only | none |
| hl_admin | all tables, including users and audit_log | all tables | all tables except audit_log (triggers block UPDATE/DELETE for everyone) | CREATE, ALTER, DROP, INDEX, views, routines, triggers; no GRANT OPTION |
| hl_app (web app) | all tables | all tables | all tables | none: no DDL, no FILE, SUPER or GRANT |

## 5.3 Authentication, authorization and encryption
| Control | Implemented method | Code / configuration | Verification |
|---|---|---|---|
| Password handling | Werkzeug salted hash (`generate_password_hash`); minimum 10 characters; login throttle of 5 failures per 5 minutes per IP | `app.py` `login`, `user_new` | TC-SEC-06 |
| Session | Flask signed cookie, HttpOnly, SameSite=Lax; key from `HEALTHLINK_SECRET` or `secret.key` | `app.py` | TC-SEC-01 (401 when not signed in) |
| CSRF | `X-Requested-With: healthlink` header required on state-changing requests | `app.py` | TC-SEC-07 |
| Access checks | `login_required(perm)` on every staff route | `app.py` | TC-SEC-01 |
| Database accounts | Separate MySQL accounts and roles, least privilege | `db/security/001_roles_and_grants.sql` | E-SEC-02 |
| Transport: app ↔ MySQL | TLS is offered by MySQL 8.4 by default; set `DB_SSL_CA` to verify the server certificate; optionally `ALTER USER … REQUIRE SSL` | `database.py`, `.env` | `db_roles_check.py` records the negotiated TLS version and cipher per connection. **Configured, evidence appears after you run the check** |
| Transport: browser ↔ app | Not implemented: the app serves plain HTTP on localhost/LAN | — | State this as a limitation; put a TLS reverse proxy in front for any real deployment |
| Data encryption at rest | Not implemented: no InnoDB tablespace encryption or field encryption. The check reports the number of encrypted tables (expected 0) | — | `db_roles_check.py` (`encryption_at_rest`). To enable: configure a keyring component, then `ALTER TABLE … ENCRYPTION='Y'` |
| Injection prevention | Parameterized queries everywhere (`?` → `%s` placeholders) | `app.py` `q`/`one`/`ex` | TC-SEC-02 |
| Audit integrity | Hash-chained, append-only `audit_log` | `app.py` `audit`, triggers in migration 002 | TC-SEC-04, 05, 05b |

## Applying and checking the database roles
1. Run migrations 001–005, then edit the four `CHANGE_ME_*` passwords in `db/security/001_roles_and_grants.sql` and run it as root.
2. Put the new passwords in your shell (not in the repository): `HL_DB_STAFF_PW`, `HL_DB_MANAGER_PW`, `HL_DB_ADMIN_PW`, `HL_APP_PW`.
3. `python tools/db_roles_check.py`. Expect every case PASS. Cite E-SEC-02 in Section 5.5 as TC-SEC-11.
4. To run the web app under the least-privilege account, set `DB_USER=hl_app` and its password in `.env`. Tools that need DDL (`benchmark.py`, `dr_tests.py`, tests) keep using the original administrative account.

## Known gaps to report in 5.6
| Priority | Gap | Corrective action |
|---|---|---|
| High | No HTTPS between browser and app | Reverse proxy with TLS before any non-local use |
| Medium | No encryption at rest | Enable keyring + tablespace encryption, or encrypt sensitive columns |
| Medium | The web app uses one database account, so MySQL cannot tell staff from managers | Per-role connections or per-request `SET ROLE` |
| Low | Login throttle is in process memory (resets on restart, not shared across workers) | Store counters in the database |
