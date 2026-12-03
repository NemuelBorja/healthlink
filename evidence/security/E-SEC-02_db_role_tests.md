# Database role tests (E-SEC-02)

Run 2026-12-03T19:59:54+08:00 on schema `healthlink`. Denied = refused by MySQL for privileges. Skipped: none.

| Role | Operation | Expected | Actual | Result | MySQL message |
|---|---|---|---|---|---|
| hl_staff | read patients | allow | allow | PASS |  |
| hl_staff | update appointments | allow | allow | PASS |  |
| hl_staff | run completion procedure | allow | allow | PASS | 1644: ticket not found |
| hl_staff | read sms log | deny | deny | PASS | 1142: SELECT command denied to user 'hl_db_staff'@'localhost' for table 'sms_outbox' |
| hl_staff | read users table | deny | deny | PASS | 1142: SELECT command denied to user 'hl_db_staff'@'localhost' for table 'users' |
| hl_staff | delete a visit | deny | deny | PASS | 1142: DELETE command denied to user 'hl_db_staff'@'localhost' for table 'visits' |
| hl_staff | edit an advisory | deny | deny | PASS | 1142: UPDATE command denied to user 'hl_db_staff'@'localhost' for table 'advisories' |
| hl_staff | read audit log detail | deny | deny | PASS | 1143: SELECT command denied to user 'hl_db_staff'@'localhost' for column 'action' in table 'audit_log' |
| hl_staff | update audit log | deny | deny | PASS | 1142: UPDATE command denied to user 'hl_db_staff'@'localhost' for table 'audit_log' |
| hl_staff | read warehouse fact | deny | deny | PASS | 1142: SELECT command denied to user 'hl_db_staff'@'localhost' for table 'fact_visits' |
| hl_staff | create a table | deny | deny | PASS | 1142: CREATE command denied to user 'hl_db_staff'@'localhost' for table 'zz_probe' |
| hl_manager | read sms log | allow | allow | PASS |  |
| hl_manager | edit an advisory | allow | allow | PASS |  |
| hl_manager | read warehouse fact | allow | allow | PASS |  |
| hl_manager | refresh warehouse | allow | allow | PASS |  |
| hl_manager | read users table | deny | deny | PASS | 1142: SELECT command denied to user 'hl_db_manager'@'localhost' for table 'users' |
| hl_manager | read audit log detail | deny | deny | PASS | 1143: SELECT command denied to user 'hl_db_manager'@'localhost' for column 'action' in table 'audit_log' |
| hl_manager | delete a patient | deny | deny | PASS | 1142: DELETE command denied to user 'hl_db_manager'@'localhost' for table 'patients' |
| hl_manager | create a table | deny | deny | PASS | 1142: CREATE command denied to user 'hl_db_manager'@'localhost' for table 'zz_probe' |
| hl_admin | read users table | allow | allow | PASS |  |
| hl_admin | read audit log | allow | allow | PASS |  |
| hl_admin | manage centers | allow | allow | PASS |  |
| hl_admin | DDL: create and drop probe table | allow | allow | PASS |  |
| hl_admin | grant privileges to others | deny | deny | PASS | 1142: GRANT command denied to user 'hl_db_admin'@'localhost' for table 'patients' |
| hl_app | normal DML | allow | allow | PASS |  |
| hl_app | create a table | deny | deny | PASS | 1142: CREATE command denied to user 'hl_app'@'localhost' for table 'zz_probe' |
| hl_app | drop a table | deny | deny | PASS | 1142: DROP command denied to user 'hl_app'@'localhost' for table 'zz_probe_missing' |

## Transport and storage

| Role | Account | Active role | TLS version | Cipher |
|---|---|---|---|---|
| hl_staff | hl_db_staff | `hl_staff`@`%` | TLSv1.3 | TLS_AES_128_GCM_SHA256 |
| hl_manager | hl_db_manager | `hl_manager`@`%` | TLSv1.3 | TLS_AES_128_GCM_SHA256 |
| hl_admin | hl_db_admin | `hl_admin`@`%` | TLSv1.3 | TLS_AES_128_GCM_SHA256 |
| hl_app | hl_app | `hl_app`@`%` | TLSv1.3 | TLS_AES_128_GCM_SHA256 |

Tables: 22; encrypted at rest: 0; require_secure_transport = 0.
