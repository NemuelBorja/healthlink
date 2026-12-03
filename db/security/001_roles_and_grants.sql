-- 001_roles_and_grants.sql — database-level access control (template Section 5.2 / 5.3).
-- Run as a MySQL administrator AFTER migrations 001-005. EDIT THE PASSWORDS BELOW FIRST and keep them out of the repository
-- (put them in .env / your password manager). Re-running is safe: grants are re-applied, existing accounts keep their passwords.
--
-- Application authentication (users table, hashed passwords, session cookie) is separate from these database privileges:
--   * hl_app   : what app.py connects with (set DB_USER/DB_PASSWORD in .env). DML + EXECUTE only: no DDL, no FILE/SUPER/GRANT.
--   * hl_staff / hl_manager / hl_admin : least-privilege roles that mirror ROLE_PERMS in app.py, for direct database access
--                (reports, support, audits) and for tools/db_roles_check.py, which proves what each role can and cannot do.

USE healthlink;

CREATE ROLE IF NOT EXISTS hl_app, hl_staff, hl_manager, hl_admin;

-- ---------------------------------------------------------------- hl_app (the web application)
GRANT SELECT, INSERT, UPDATE, DELETE, EXECUTE ON healthlink.* TO hl_app;

-- ---------------------------------------------------------------- hl_staff  (app permission group: ops)
GRANT SELECT ON healthlink.services       TO hl_staff;
GRANT SELECT ON healthlink.availability   TO hl_staff;
GRANT SELECT ON healthlink.advisories     TO hl_staff;
GRANT SELECT, INSERT, UPDATE ON healthlink.patients      TO hl_staff;
GRANT SELECT, INSERT, UPDATE ON healthlink.appointments TO hl_staff;
GRANT SELECT, INSERT, UPDATE ON healthlink.tickets      TO hl_staff;
GRANT SELECT, INSERT, UPDATE ON healthlink.visits       TO hl_staff;
GRANT INSERT ON healthlink.sms_outbox TO hl_staff;                          -- may queue an SMS, may not read the log
GRANT INSERT ON healthlink.audit_log  TO hl_staff;                          -- append only (triggers also block UPDATE/DELETE)
GRANT SELECT (id, row_hash) ON healthlink.audit_log TO hl_staff;            -- needed to extend the hash chain, nothing more
GRANT EXECUTE ON PROCEDURE healthlink.sp_book_appointment TO hl_staff;
GRANT EXECUTE ON PROCEDURE healthlink.sp_complete_ticket  TO hl_staff;

-- ---------------------------------------------------------------- hl_manager (ops, advisory, sms, reports, bi)
GRANT hl_staff TO hl_manager;
GRANT SELECT ON healthlink.sms_outbox TO hl_manager;
GRANT INSERT, UPDATE ON healthlink.advisories   TO hl_manager;
GRANT INSERT, UPDATE ON healthlink.availability TO hl_manager;
GRANT SELECT ON healthlink.v_visit_detail  TO hl_manager;
GRANT SELECT ON healthlink.v_daily_summary TO hl_manager;
GRANT SELECT, INSERT, UPDATE, DELETE ON healthlink.dim_date          TO hl_manager;   -- ETL refresh (/api/bi/refresh)
GRANT SELECT, INSERT, UPDATE, DELETE ON healthlink.dim_service       TO hl_manager;
GRANT SELECT, INSERT, UPDATE, DELETE ON healthlink.dim_patient       TO hl_manager;
GRANT SELECT, INSERT, UPDATE, DELETE ON healthlink.dim_center        TO hl_manager;
GRANT SELECT, INSERT, UPDATE, DELETE ON healthlink.fact_visits       TO hl_manager;
GRANT SELECT, INSERT, UPDATE, DELETE ON healthlink.fact_appointments TO hl_manager;
GRANT SELECT, INSERT, UPDATE, DELETE ON healthlink.etl_runs          TO hl_manager;
GRANT SELECT, INSERT, UPDATE, DELETE ON healthlink.etl_rejects       TO hl_manager;
GRANT SELECT ON healthlink.centers TO hl_manager;                            -- ETL reads the center dimension source

-- ---------------------------------------------------------------- hl_admin (users, centers, audit, maintenance)
GRANT SELECT, INSERT, UPDATE, DELETE, EXECUTE ON healthlink.* TO hl_admin;
GRANT CREATE, ALTER, DROP, INDEX, CREATE VIEW, CREATE ROUTINE, ALTER ROUTINE, TRIGGER ON healthlink.* TO hl_admin;
-- audit_log stays append-only for everyone, admin included: triggers trg_audit_no_update / trg_audit_no_delete.

-- ---------------------------------------------------------------- accounts (CHANGE THE PASSWORDS)
CREATE USER IF NOT EXISTS 'hl_app'@'localhost'        IDENTIFIED BY 'app_password';
CREATE USER IF NOT EXISTS 'hl_db_staff'@'localhost'   IDENTIFIED BY 'staff_password';
CREATE USER IF NOT EXISTS 'hl_db_manager'@'localhost' IDENTIFIED BY 'manager_password';
CREATE USER IF NOT EXISTS 'hl_db_admin'@'localhost'   IDENTIFIED BY 'admin_password';

GRANT hl_app     TO 'hl_app'@'localhost';
GRANT hl_staff   TO 'hl_db_staff'@'localhost';
GRANT hl_manager TO 'hl_db_manager'@'localhost';
GRANT hl_admin   TO 'hl_db_admin'@'localhost';
SET DEFAULT ROLE hl_app     TO 'hl_app'@'localhost';                         -- roles are inactive at login unless made default
SET DEFAULT ROLE hl_staff   TO 'hl_db_staff'@'localhost';
SET DEFAULT ROLE hl_manager TO 'hl_db_manager'@'localhost';
SET DEFAULT ROLE hl_admin   TO 'hl_db_admin'@'localhost';

-- Optional hardening once TLS is confirmed (python tools/db_roles_check.py prints the cipher of each connection):
-- ALTER USER 'hl_app'@'localhost', 'hl_db_staff'@'localhost', 'hl_db_manager'@'localhost', 'hl_db_admin'@'localhost' REQUIRE SSL;
