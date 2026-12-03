# Query benchmark (before/after) — MySQL

Improvement = (before − after) / before × 100. Median of 15 runs.

| Query | Purpose | Rows in table | Before median (ms) | After median (ms) | Change (%) | Plan before → after |
|---|---|---|---|---|---|---|
| Q-01 | Patient identity lookup at booking (200 lookups/run) | 5000 | 316.98 | 32.00 | 89.9 | patients: type=ALL key=None rows~4899 extra=Using where → patients: type=const key=uq_patients_name_birthdate rows~1 |
| Q-02 | Report: visits per service, last 30 days (JOIN + GROUP BY) | 10684 | 3.39 | 1.32 | 61.0 | s: type=ALL key=None rows~4 extra=Using temporary; v: type=ref key=fk_visits_ser → v: type=range key=ix_visits_day_service rows~1811 extra=Using where; Using index |
| Q-03 | Report: appointment status counts, last 30 days | 10537 | 2.49 | 1.09 | 56.3 | appointments: type=ALL key=None rows~10640 extra=Using where; Using temporary → appointments: type=range key=ix_appt_day_status rows~1799 extra=Using where; Usi |
| Q-04 | Patient visit history (200 patients/run) | 10684 | 35.17 | 35.69 | -1.5 (regression) | v: type=ref key=fkb_ix_visits_patient_day rows~48 extra=Using filesort; s: type= → v: type=ref key=ix_visits_patient_day rows~48 extra=Backward index scan; s: type |
| Q-05 | Report: average waiting time, last 30 days | 10684 | 2.96 | 2.48 | 16.0 | tickets: type=ALL key=None rows~10692 extra=Using where → tickets: type=range key=ix_tickets_day rows~1811 extra=Using index condition |

## Environment and tradeoff
```json
{
 "os": "Windows-11-10.0.26300-SP0",
 "cpu": "AMD64 Family 25 Model 33 Stepping 2, AuthenticAMD",
 "python": "3.14.2",
 "mysql": "8.4.13",
 "schema": "healthlink",
 "runs_per_query": 15,
 "warmup": "2 executions, same connection (warm InnoDB buffer pool)",
 "concurrency": "single connection",
 "rows": {
  "patients": 5000,
  "appointments": 10537,
  "tickets": 10684,
  "visits": 10684,
  "sms_outbox": 31905
 },
 "bytes_used_without_indexes": 18776064,
 "bytes_used_with_indexes": 20365312,
 "insert_5000_visits_ms_without_indexes": 66.0,
 "insert_5000_visits_ms_with_indexes": 78.2,
 "date_window": [
  "2026-11-03",
  "2026-12-02"
 ],
 "baseline_note": "FK-backing indexes cannot be dropped in InnoDB; \"before\" keeps a single-column FK index where a 003 index backed a foreign key"
}
```

## Full SQL and plans
### Q-01
Before SQL: `SELECT * FROM patients WHERE lower(full_name)=lower(%s) AND birthdate=%s`

Before plan: ['patients: type=ALL key=None rows~4899 extra=Using where']

After SQL: `SELECT * FROM patients WHERE full_name=%s AND birthdate=%s`

After plan: ['patients: type=const key=uq_patients_name_birthdate rows~1']

### Q-02
Before SQL: `SELECT s.name,COUNT(*) n FROM visits v JOIN services s ON s.id=v.service_id WHERE v.`day` BETWEEN %s AND %s GROUP BY s.name`

Before plan: ['s: type=ALL key=None rows~4 extra=Using temporary', 'v: type=ref key=fk_visits_service rows~2640 extra=Using where']

After SQL: `SELECT s.name,COUNT(*) n FROM visits v JOIN services s ON s.id=v.service_id WHERE v.`day` BETWEEN %s AND %s GROUP BY s.name`

After plan: ['v: type=range key=ix_visits_day_service rows~1811 extra=Using where; Using index; Using temporary', 's: type=eq_ref key=PRIMARY rows~1']

### Q-03
Before SQL: `SELECT status,COUNT(*) n FROM appointments WHERE `day` BETWEEN %s AND %s GROUP BY status`

Before plan: ['appointments: type=ALL key=None rows~10640 extra=Using where; Using temporary']

After SQL: `SELECT status,COUNT(*) n FROM appointments WHERE `day` BETWEEN %s AND %s GROUP BY status`

After plan: ['appointments: type=range key=ix_appt_day_status rows~1799 extra=Using where; Using index; Using temporary']

### Q-04
Before SQL: `SELECT v.`day`,s.name FROM visits v JOIN services s ON s.id=v.service_id WHERE v.patient_id=%s ORDER BY v.`day` DESC`

Before plan: ['v: type=ref key=fkb_ix_visits_patient_day rows~48 extra=Using filesort', 's: type=eq_ref key=PRIMARY rows~1']

After SQL: `SELECT v.`day`,s.name FROM visits v JOIN services s ON s.id=v.service_id WHERE v.patient_id=%s ORDER BY v.`day` DESC`

After plan: ['v: type=ref key=ix_visits_patient_day rows~48 extra=Backward index scan', 's: type=eq_ref key=PRIMARY rows~1']

### Q-05
Before SQL: `SELECT ROUND(AVG(TIMESTAMPDIFF(SECOND,created_at,called_at)/60),1) FROM tickets WHERE called_at IS NOT NULL AND `day` BETWEEN %s AND %s`

Before plan: ['tickets: type=ALL key=None rows~10692 extra=Using where']

After SQL: `SELECT ROUND(AVG(TIMESTAMPDIFF(SECOND,created_at,called_at)/60),1) FROM tickets WHERE called_at IS NOT NULL AND `day` BETWEEN %s AND %s`

After plan: ['tickets: type=range key=ix_tickets_day rows~1811 extra=Using index condition']
