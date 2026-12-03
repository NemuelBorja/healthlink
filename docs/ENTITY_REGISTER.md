# Entity register (Section 3.2)

Row counts from schema `healthlink` at generation time (exact COUNT(*)).

| Table | Primary key | Foreign keys | Rows |
|---|---|---|---|
| advisories | id | created_by→users | 0 |
| appointments | id | patient_id→patients, service_id→services | 10537 |
| audit_log | id | user_id→users | 0 |
| availability | service_id, day | service_id→services | 0 |
| center_modules | center_id, module_id | center_id→centers, module_id→module_catalog | 24 |
| centers | id | - | 5 |
| module_catalog | id | - | 8 |
| module_dependencies | module_id, depends_on | depends_on→module_catalog, module_id→module_catalog | 3 |
| patients | id | - | 5000 |
| services | id | - | 4 |
| sms_outbox | id | patient_id→patients | 31905 |
| tickets | id | appointment_id→appointments, patient_id→patients, service_id→services | 10684 |
| users | id | - | 9 |
| visits | id | patient_id→patients, service_id→services, ticket_id→tickets, handled_by→users | 10684 |
| dim_center | center_key | - | 1 |
| dim_date | date_key | - | 180 |
| dim_patient | patient_key | - | 5000 |
| dim_service | service_key | - | 4 |
| etl_rejects | id | - | 0 |
| etl_runs | id | - | 16 |
| fact_appointments | appointment_id | center_key→dim_center, date_key→dim_date, patient_key→dim_patient, service_key→dim_service | 10537 |
| fact_visits | visit_id | center_key→dim_center, date_key→dim_date, patient_key→dim_patient, service_key→dim_service | 110684 |
