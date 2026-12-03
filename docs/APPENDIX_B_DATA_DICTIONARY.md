# Appendix B. Complete Data Dictionary

Generated from the live schema `healthlink` (MySQL 8.4.13) by tools/gen_docs.py. Add business descriptions as column comments in the DDL, then regenerate.

## Operational database (migrations 001–003)

| Table | Column | Type | Null? | Key / constraint | Description |
|---|---|---|---|---|---|
| advisories | id | bigint | No | PK, AUTO_INCREMENT |  |
| advisories | title | varchar(255) | No |  |  |
| advisories | body | text | No |  |  |
| advisories | kind | varchar(20) | No |  |  |
| advisories | status | varchar(20) | No |  |  |
| advisories | valid_on | varchar(10) | No |  |  |
| advisories | created_by | bigint | Yes | FK → users.id |  |
| advisories | created_at | varchar(40) | No |  |  |
| appointments | id | bigint | No | PK, AUTO_INCREMENT |  |
| appointments | ref | varchar(100) | No | UNIQUE |  |
| appointments | patient_id | bigint | No | FK → patients.id |  |
| appointments | service_id | bigint | No | FK → services.id |  |
| appointments | day | varchar(10) | No |  |  |
| appointments | slot | varchar(30) | No |  |  |
| appointments | status | varchar(30) | No |  |  |
| appointments | created_at | varchar(40) | No |  |  |
| audit_log | id | bigint | No | PK, AUTO_INCREMENT |  |
| audit_log | user_id | bigint | Yes | FK → users.id |  |
| audit_log | action | varchar(255) | No |  |  |
| audit_log | entity | varchar(100) | Yes |  |  |
| audit_log | entity_id | bigint | Yes |  |  |
| audit_log | at | varchar(40) | No |  |  |
| audit_log | detail | text | Yes |  |  |
| audit_log | ip | varchar(45) | Yes |  |  |
| audit_log | prev_hash | varchar(128) | No | default  |  |
| audit_log | row_hash | varchar(128) | No | default  |  |
| availability | service_id | bigint | No | PK, FK → services.id |  |
| availability | day | varchar(10) | No | PK |  |
| availability | status | varchar(20) | No |  |  |
| availability | note | text | Yes |  |  |
| center_modules | center_id | bigint | No | PK, FK → centers.id |  |
| center_modules | module_id | varchar(100) | No | PK, FK → module_catalog.id |  |
| center_modules | status | varchar(20) | No | default installed |  |
| center_modules | config | varchar(4000) | No | default {} |  |
| center_modules | installed_at | varchar(40) | No |  |  |
| centers | id | bigint | No | PK, AUTO_INCREMENT |  |
| centers | code | varchar(50) | No | UNIQUE |  |
| centers | name | varchar(255) | No |  |  |
| centers | barangay | varchar(150) | No |  |  |
| centers | address | varchar(500) | No | default  |  |
| centers | contact | varchar(100) | No | default  |  |
| centers | operating_hours | varchar(100) | No | default 08:00ÔÇô17:00 |  |
| centers | status | varchar(20) | No | default active |  |
| centers | created_at | varchar(40) | No |  |  |
| module_catalog | id | varchar(100) | No | PK |  |
| module_catalog | name | varchar(255) | No |  |  |
| module_catalog | description | text | No |  |  |
| module_catalog | category | varchar(100) | No |  |  |
| module_catalog | dependencies | varchar(1000) | No | default  |  |
| module_catalog | active | tinyint | No | default 1 |  |
| module_dependencies | module_id | varchar(100) | No | PK, FK → module_catalog.id |  |
| module_dependencies | depends_on | varchar(100) | No | PK, FK → module_catalog.id |  |
| patients | id | bigint | No | PK, AUTO_INCREMENT |  |
| patients | patient_no | varchar(50) | No | UNIQUE |  |
| patients | full_name | varchar(255) | No |  |  |
| patients | birthdate | varchar(10) | No |  |  |
| patients | sex | varchar(30) | Yes |  |  |
| patients | barangay | varchar(150) | Yes |  |  |
| patients | mobile | varchar(20) | No |  |  |
| patients | guardian | varchar(255) | Yes |  |  |
| patients | created_at | varchar(40) | No |  |  |
| services | id | bigint | No | PK, AUTO_INCREMENT |  |
| services | code | varchar(50) | No | UNIQUE |  |
| services | name | varchar(255) | No |  |  |
| services | open_time | varchar(20) | No |  |  |
| services | close_time | varchar(20) | No |  |  |
| services | slot_minutes | int | No |  |  |
| services | capacity_per_slot | int | No |  |  |
| services | active | tinyint | No | default 1 |  |
| sms_outbox | id | bigint | No | PK, AUTO_INCREMENT |  |
| sms_outbox | patient_id | bigint | Yes | FK → patients.id |  |
| sms_outbox | mobile | varchar(20) | No |  |  |
| sms_outbox | event | varchar(100) | No |  |  |
| sms_outbox | message | text | No |  |  |
| sms_outbox | status | varchar(30) | No |  |  |
| sms_outbox | created_at | varchar(40) | No |  |  |
| tickets | id | bigint | No | PK, AUTO_INCREMENT |  |
| tickets | code | varchar(100) | No |  |  |
| tickets | service_id | bigint | No | FK → services.id |  |
| tickets | day | varchar(10) | No |  |  |
| tickets | seq | int | No |  |  |
| tickets | patient_id | bigint | No | FK → patients.id |  |
| tickets | appointment_id | bigint | Yes | FK → appointments.id |  |
| tickets | status | varchar(20) | No |  |  |
| tickets | counter | varchar(100) | Yes |  |  |
| tickets | created_at | varchar(40) | No |  |  |
| tickets | called_at | varchar(40) | Yes |  |  |
| tickets | finished_at | varchar(40) | Yes |  |  |
| users | id | bigint | No | PK, AUTO_INCREMENT |  |
| users | username | varchar(100) | No | UNIQUE |  |
| users | password_hash | varchar(255) | No |  |  |
| users | full_name | varchar(255) | No |  |  |
| users | role | varchar(20) | No |  |  |
| users | active | tinyint | No | default 1 |  |
| visits | id | bigint | No | PK, AUTO_INCREMENT |  |
| visits | patient_id | bigint | No | FK → patients.id |  |
| visits | service_id | bigint | No | FK → services.id |  |
| visits | day | varchar(10) | No |  |  |
| visits | ticket_id | bigint | Yes | FK → tickets.id |  |
| visits | handled_by | bigint | Yes | FK → users.id |  |
| visits | remarks | text | Yes |  |  |

Composite UNIQUE keys and CHECK constraints:

| Table | Constraint | Definition |
|---|---|---|
| patients | uq_patients_name_birthdate | UNIQUE (full_name, birthdate) |
| tickets | uq_tickets_service_day_seq | UNIQUE (service_id, day, seq) |
| advisories | ck_advisories_kind | CHECK (`kind` in (_cp850\'notice\',_cp850\'urgent\')) |
| advisories | ck_advisories_status | CHECK (`status` in (_cp850\'draft\',_cp850\'published\',_cp850\'withdrawn\')) |
| appointments | ck_appointments_status | CHECK (`status` in (_utf8mb4\'booked\',_utf8mb4\'checked_in\',_utf8mb4\'completed\',_utf8mb4\'cancelled\',_utf8mb4\'no_show\')) |
| availability | ck_availability_status | CHECK (`status` in (_cp850\'open\',_cp850\'limited\',_cp850\'closed\')) |
| center_modules | ck_center_modules_status | CHECK (`status` in (_cp850\'installed\',_cp850\'disabled\')) |
| centers | ck_centers_status | CHECK (`status` in (_cp850\'active\',_cp850\'inactive\')) |
| module_dependencies | ck_module_dependencies_not_self | CHECK (`module_id` <> `depends_on`) |
| tickets | ck_tickets_status | CHECK (`status` in (_utf8mb4\'waiting\',_utf8mb4\'called\',_utf8mb4\'done\',_utf8mb4\'skipped\')) |
| users | ck_users_role | CHECK (`role` in (_utf8mb4\'admin\',_utf8mb4\'manager\',_utf8mb4\'staff\')) |

## Data warehouse and ETL tables (migration 004)

| Table | Column | Type | Null? | Key / constraint | Description |
|---|---|---|---|---|---|
| dim_center | center_key | bigint | No | PK |  |
| dim_center | center_id | bigint | No | UNIQUE |  |
| dim_center | code | varchar(50) | Yes |  |  |
| dim_center | name | varchar(255) | Yes |  |  |
| dim_center | barangay | varchar(150) | Yes |  |  |
| dim_date | date_key | int | No | PK |  |
| dim_date | full_date | varchar(10) | No | UNIQUE |  |
| dim_date | year | int | Yes |  |  |
| dim_date | month | int | Yes |  |  |
| dim_date | month_label | varchar(7) | Yes |  |  |
| dim_date | day | int | Yes |  |  |
| dim_date | weekday | int | Yes |  |  |
| dim_date | weekday_name | varchar(3) | Yes |  |  |
| dim_date | is_weekend | tinyint | Yes |  |  |
| dim_patient | patient_key | bigint | No | PK |  |
| dim_patient | patient_id | bigint | No | UNIQUE |  |
| dim_patient | sex | varchar(30) | Yes |  |  |
| dim_patient | age_group | varchar(10) | Yes |  |  |
| dim_patient | barangay | varchar(150) | Yes |  |  |
| dim_service | service_key | bigint | No | PK |  |
| dim_service | service_id | bigint | No | UNIQUE |  |
| dim_service | code | varchar(50) | Yes |  |  |
| dim_service | name | varchar(255) | Yes |  |  |
| etl_rejects | id | bigint | No | PK, AUTO_INCREMENT |  |
| etl_rejects | run_id | bigint | Yes |  |  |
| etl_rejects | source | varchar(30) | Yes |  |  |
| etl_rejects | source_id | bigint | Yes |  |  |
| etl_rejects | reason | varchar(255) | Yes |  |  |
| etl_rejects | at | varchar(40) | Yes |  |  |
| etl_runs | id | bigint | No | PK, AUTO_INCREMENT |  |
| etl_runs | started_at | varchar(40) | Yes |  |  |
| etl_runs | finished_at | varchar(40) | Yes |  |  |
| etl_runs | seconds | double | Yes |  |  |
| etl_runs | summary | longtext | Yes |  |  |
| fact_appointments | appointment_id | bigint | No | PK |  |
| fact_appointments | date_key | int | No | FK → dim_date.date_key |  |
| fact_appointments | service_key | bigint | No | FK → dim_service.service_key |  |
| fact_appointments | patient_key | bigint | No | FK → dim_patient.patient_key |  |
| fact_appointments | center_key | bigint | No | FK → dim_center.center_key |  |
| fact_appointments | status | varchar(30) | No |  |  |
| fact_appointments | is_no_show | tinyint | No |  |  |
| fact_visits | visit_id | bigint | No | PK |  |
| fact_visits | date_key | int | No | FK → dim_date.date_key |  |
| fact_visits | service_key | bigint | No | FK → dim_service.service_key |  |
| fact_visits | patient_key | bigint | No | FK → dim_patient.patient_key |  |
| fact_visits | center_key | bigint | No | FK → dim_center.center_key |  |
| fact_visits | via_appointment | tinyint | No |  |  |
| fact_visits | wait_min | double | Yes |  |  |
| fact_visits | service_min | double | Yes |  |  |

## NoSQL collection `notification_events` (TinyDB document store)

| Field | Type | Description |
|---|---|---|
| event | string | booking_confirmation, queue_number, queue_call, ... |
| patient_id | integer | reference to patients.id (logical, not enforced) |
| mobile_last4 | string | masked mobile number |
| message_len | integer | length of the SMS text |
| status | string | simulated / queued / sent / failed |
| payload | object | event-specific fields (e.g. ref, service, day, slot or code, counter) |
| created_at | ISO datetime | creation time |
