-- 002_require_tls.sql — make MySQL refuse unencrypted connections (template Section 5.3, evidence E-SEC-03 / TLS-03).
-- Run as a MySQL administrator AFTER 001_roles_and_grants.sql. MySQL 8.4 creates a server certificate automatically; it works once clients use TLS.
-- Before running: set DB_SSL_CA in .env to the server's CA file (ca.pem in the MySQL data directory, e.g. C:\ProgramData\MySQL\MySQL Server 8.4\Data\ca.pem)
-- and confirm `python tools/tls_check.py` shows TLS-01 PASS, otherwise the application will lose its database connection.
ALTER USER 'healthlink_user'@'localhost', 'hl_app'@'localhost', 'hl_db_staff'@'localhost', 'hl_db_manager'@'localhost', 'hl_db_admin'@'localhost' REQUIRE SSL;
-- Server-wide (applies to every account, TCP connections only); persists across restarts:
SET PERSIST require_secure_transport = ON;
