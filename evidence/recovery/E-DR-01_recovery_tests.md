# Recovery test record (Appendix D format) — MySQL
Tests run on scratch schemas `hl_dr_primary` / `hl_dr_replica` copied from `healthlink`; the source schema was only read.

| Field | TC-DR-01 Restore from backup |
|---|---|
| Date | 2026-12-03T20:45:30.627+08:00 |
| Initial state | {'visits': 10684, 'patients': 5000, 'audit_log': 0} |
| Backup file / SHA-256 | healthlink_20261203_204433_839879.sql / 9147873a9b9bf2406bd689245981b79617aaa7cb09839a81653e549445f77aac (11725578 bytes, 1.045 s) |
| Failure simulated | primary schema dropped after 25 post-backup writes (simulated) |
| Service stopped / restored | 2026-12-03T20:44:34.900+08:00 / 2026-12-03T20:44:52.769+08:00 |
| Restore duration / downtime | 17.261 s / 17.869 s |
| Data loss since backup | 25 rows (writes after the last backup are NOT recoverable from backup alone) |
| Restored state equals backup state | True (dump completeness check=ok) |
| Result | PASS |

## TC-DR-03 Replica consistency
Mode: asynchronous snapshot (mysqldump logical copy into a replica schema). Initial sync 26.917 s; identical=True over 195283 rows.
After 10 new primary writes the replica differed ({'visits': (10694, 10684)}); re-sync lag 6.65 s; identical after resync=True. Result: PASS

## TC-DR-02 Failover
Primary stopped at 2026-12-03T20:45:29.265+08:00. Application served logins and writes from the replica after 1.045 s (manual: start application with DB_NAME pointing to the replica schema). Status: {'login': 200, 'write': 200}.
7 writes made after the last replication were not on the replica (RPO exposure of snapshot replication). Result: PASS
