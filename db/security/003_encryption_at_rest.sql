-- DO NOT RUN THIS FILE DIRECTLY: use `python tools/apply_encryption.py`, which refuses to touch anything unless a keyring is active.
-- (Running it without a keyring fails with MySQL error 3185 "Can't find master key from keyring".)
-- 003_encryption_at_rest.sql — OPTIONAL InnoDB tablespace encryption for tables that hold personal data (template Section 5.3 "Data encryption").
-- PREREQUISITE (server side, outside this repository): a keyring component must be loaded, otherwise every statement below fails with
-- "Can't find master key from keyring" (error 3185). MySQL 8.4 component_keyring_file (fine for a course demo; production needs a KMS/enterprise keyring).
-- Run PowerShell as Administrator; confirm the two folders first with  SHOW VARIABLES WHERE Variable_name IN ('basedir','plugin_dir');
--   $bin  = "C:\Program Files\MySQL\MySQL Server 8.4\bin"          # folder that holds mysqld.exe
--   $plug = "C:\Program Files\MySQL\MySQL Server 8.4\lib\plugin"   # = plugin_dir
--   $kr   = "C:\ProgramData\MySQL\MySQL Server 8.4\Keyring"        # must NOT be inside the data directory or Program Files
--   New-Item -ItemType Directory -Force $kr; icacls $kr /grant "NT AUTHORITY\NETWORK SERVICE:(OI)(CI)M"
--   Set-Content -Encoding ascii "$bin\mysqld.my" '{ "components": "file://component_keyring_file" }'
--   Set-Content -Encoding ascii "$plug\component_keyring_file.cnf" '{ "path": "C:/ProgramData/MySQL/MySQL Server 8.4/Keyring/component_keyring_file.keys", "read_only": false }'
--   Restart-Service MySQL84                                            # service name: Get-Service MySQL*
-- Then confirm:  SELECT * FROM performance_schema.keyring_component_status;   (Component_status = Active). If MySQL will not start, delete mysqld.my and read the error log.
-- Back up the keyring file separately: without it the encrypted tables cannot be read or restored. Run as a MySQL administrator.
-- Note: mysqldump output then contains ENCRYPTION='Y', so tools/dr_tests.py and the test schema also need the keyring on that server.
USE healthlink;
ALTER TABLE patients     ENCRYPTION = 'Y';
ALTER TABLE users        ENCRYPTION = 'Y';
ALTER TABLE sms_outbox   ENCRYPTION = 'Y';
ALTER TABLE appointments ENCRYPTION = 'Y';
ALTER TABLE tickets      ENCRYPTION = 'Y';
ALTER TABLE visits       ENCRYPTION = 'Y';
ALTER TABLE audit_log    ENCRYPTION = 'Y';
-- Verify (tools/db_roles_check.py also reports this count as encryption_at_rest):
SELECT table_name, create_options FROM information_schema.tables WHERE table_schema = 'healthlink' AND create_options LIKE '%ENCRYPTION%';
