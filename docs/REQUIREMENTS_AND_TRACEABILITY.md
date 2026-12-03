# Requirements and traceability (Sections 1.6, 1.7, 11.3)
| ID | Requirement (verifiable) | Implementation | Test |
|---|---|---|---|
| FR-01 | The system must record a public appointment, an SMS outbox row and an audit row in one transaction. | app.py `p_book` | TC-FR-01 |
| FR-02 | The system must reject a booking when the slot is full (app check and DB trigger `trg_appt_capacity`). | `slot_list`, trigger | TC-FR-02, TC-SEC-09 |
| FR-03 | The system must create a visit when a called ticket is marked done. | `q_act` | TC-FR-03 |
| FR-04 | The system must reject a second active booking for the same patient, service and day. | `p_book` | TC-FR-04 |
| FR-05 | The system must refuse centers/modules whose dependencies are missing (table `module_dependencies`). | `admin_center_create`, `admin_module_toggle` | TC-FR-05 |
| FR-06 | The database must provide stored procedures for booking an appointment (service lock, duplicate rule, capacity) and completing a called ticket (ticket, visit, appointment) that leave no partial change when they signal an error. | `005_stored_procedures.sql` | TC-SP-01..03 |
| NFR-01 | Security: three roles (admin, manager, staff) with the permission matrix below (`ROLE_PERMS` in app.py); denied actions return 403 and are audited; audit log is append-only and hash-chained. | `ROLE_PERMS`, `audit()`, triggers | TC-SEC-01..10 |
| NFR-06 | Database privileges: MySQL roles hl_staff, hl_manager and hl_admin grant only the operations in the RBAC matrix; audit_log cannot be updated or deleted by any role. | `db/security/001_roles_and_grants.sql` | `tools/db_roles_check.py` (E-SEC-02) |
| NFR-02 | Performance: 5 benchmarked queries on 68,810 operational rows (MySQL 8.4.13); median of 15 runs before/after in evidence/performance. | `db/migrations/mysql/003_indexes.sql` | TC-PERF-01, E-PERF-01 |
| NFR-03 | Recovery: restore from a verified backup; replica consistency check; manual failover. Targets: RTO ≤ 5 min (observed restore 3.5 s, downtime 3.8 s), RPO ≤ 24 h (backup) / ≤ replication interval (replica). | `ha.py` | TC-DR-01..03 (tools/dr_tests.py) |
| NFR-04 | Data quality: ETL row counts, per-service counts, wait-minute totals reconcile; no duplicate or orphan facts; warehouse holds no names or mobile numbers. | `etl.py` | TC-ETL-01..04 |
| NFR-05 | NoSQL: each SMS event is copied as a document with masked mobile number. | `nosql_store.py` | TC-NOSQL-01..03 |

## RBAC matrix
| Role | Operations (queue, appointments, patients) | Advisories/availability | SMS log & events | Reports | BI dashboard | Audit log | Staff accounts | Centers/modules |
|---|---|---|---|---|---|---|---|---|
| staff | allow | deny | deny | deny | deny | deny | deny | deny |
| manager | allow | allow | allow | allow | allow | deny | deny | deny |
| admin | allow | allow | allow | allow | allow | allow | allow | allow |
