# Recovery test record (Appendix D format) — MySQL
Tests run on scratch schemas `hl_dr_primary` / `hl_dr_replica` copied from `healthlink`; the source schema was only read.

| Field | TC-DR-01 Restore from backup |
|---|---|
| Date | 2026-12-03T19:55:16.050+08:00 |
| Initial state | {'visits': 10684, 'patients': 5000, 'audit_log': 0} |
| Backup file / SHA-256 | healthlink_20261203_195455_502198.sql / 7b6cdf20afa0e83be2cb77eebca5a971807b9923399f292ce0ec854aa3dfd4ed (11720913 bytes, 0.253 s) |
| Failure simulated | primary schema dropped after 25 post-backup writes (simulated) |
| Service stopped / restored | 2026-12-03T19:54:55.769+08:00 / 2026-12-03T19:55:00.689+08:00 |
| Restore duration / downtime | 4.598 s / 4.92 s |
| Data loss since backup | 25 rows (writes after the last backup are NOT recoverable from backup alone) |
| Restored state equals backup state | True (dump completeness check=ok) |
| Result | PASS |

## TC-DR-03 Replica consistency
Mode: asynchronous snapshot (mysqldump logical copy into a replica schema). Initial sync 4.874 s; identical=True over 195279 rows.
After 10 new primary writes the replica differed ({'visits': (10694, 10684)}); re-sync lag 6.336 s; identical after resync=True. Result: PASS

## TC-DR-02 Failover
Primary stopped at 2026-12-03T19:55:14.786+08:00. Application served logins and writes from the replica after 0.95 s (manual: start application with DB_NAME pointing to the replica schema). Status: {'login': 200, 'write': 200}.
7 writes made after the last replication were not on the replica (RPO exposure of snapshot replication). Result: PASS
