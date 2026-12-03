-- 003_performance_indexes.sql
-- Run after 002_integrity_and_reporting.sql

USE healthlink;

CREATE INDEX ix_patients_name_bd
  ON patients(full_name, birthdate);

CREATE INDEX ix_visits_day_service
  ON visits(`day`, service_id);

CREATE INDEX ix_visits_patient_day
  ON visits(patient_id, `day`);

CREATE INDEX ix_tickets_day
  ON tickets(`day`, called_at);

CREATE INDEX ix_appt_day_status
  ON appointments(`day`, status);

CREATE INDEX ix_sms_patient
  ON sms_outbox(patient_id, id);

CREATE INDEX ix_audit_at
  ON audit_log(`at`);