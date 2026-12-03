# Transport encryption check (E-SEC-03)

Run 2026-12-03T20:45:35+08:00. Measured by `tools/tls_check.py`; NOT TESTED means the check was not run.

| ID | Check | Status | Detail |
|---|---|---|---|
| TLS-01 | App to MySQL connection is encrypted | PASS | TLSv1.3 / TLS_AES_128_GCM_SHA256 (MySQL 8.4.13) |
| TLS-02 | App verifies the MySQL server certificate | PASS | DB_SSL_CA=C:\Users\HxntaiMC\Downloads\Healthlink_Modular_Upgrade_v2\hl\certs\ca.pem |
| TLS-03 | MySQL refuses an unencrypted login | PASS | refused: 1045 Access denied for user 'healthlink_user'@'localhost' (using password: YES) (require_secure_transport=1) |
| TLS-04 | Browser to app link is HTTPS with HSTS | NOT TESTED | start the app with HEALTHLINK_TLS_CERT/KEY and re-run with --url https://127.0.0.1:5000 |
