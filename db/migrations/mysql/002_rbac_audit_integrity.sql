-- 002_integrity_and_reporting.sql
-- Run after 001_baseline.sql

USE healthlink;

-- Add manager role.
ALTER TABLE users
  DROP CHECK ck_users_role,
  ADD CONSTRAINT ck_users_role
    CHECK (role IN ('admin', 'manager', 'staff'));

-- Extend audit log.
ALTER TABLE audit_log
  ADD COLUMN detail TEXT NULL,
  ADD COLUMN ip VARCHAR(45) NULL,
  ADD COLUMN prev_hash VARCHAR(128) NOT NULL DEFAULT '',
  ADD COLUMN row_hash VARCHAR(128) NOT NULL DEFAULT '',
  ADD CONSTRAINT fk_audit_log_user
    FOREIGN KEY (user_id) REFERENCES users(id);

-- Module dependency relationship.
CREATE TABLE IF NOT EXISTS module_dependencies (
    module_id VARCHAR(100) NOT NULL,
    depends_on VARCHAR(100) NOT NULL,
    PRIMARY KEY (module_id, depends_on),
    CONSTRAINT fk_module_dependencies_module
      FOREIGN KEY (module_id) REFERENCES module_catalog(id),
    CONSTRAINT fk_module_dependencies_depends_on
      FOREIGN KEY (depends_on) REFERENCES module_catalog(id),
    CONSTRAINT ck_module_dependencies_not_self
      CHECK (module_id <> depends_on)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Convert simple, single-module dependency declarations.
INSERT IGNORE INTO module_dependencies (module_id, depends_on)
SELECT id, dependencies
FROM module_catalog
WHERE dependencies <> ''
  AND LOCATE(',', dependencies) = 0
  AND dependencies IN (SELECT id FROM module_catalog);

-- Patient mobile number validation.
DELIMITER $$

CREATE TRIGGER trg_patients_mobile_ins
BEFORE INSERT ON patients
FOR EACH ROW
BEGIN
    IF NEW.mobile NOT REGEXP '^09[0-9]{9}$' THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = 'invalid mobile number';
    END IF;
END$$

CREATE TRIGGER trg_patients_mobile_upd
BEFORE UPDATE ON patients
FOR EACH ROW
BEGIN
    IF NEW.mobile NOT REGEXP '^09[0-9]{9}$' THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = 'invalid mobile number';
    END IF;
END$$

-- Appointment slot capacity validation.
CREATE TRIGGER trg_appt_capacity
BEFORE INSERT ON appointments
FOR EACH ROW
BEGIN
    DECLARE current_count INT DEFAULT 0;
    DECLARE slot_capacity INT DEFAULT NULL;

    IF NEW.status IN ('booked', 'checked_in', 'completed') THEN

        SELECT capacity_per_slot
          INTO slot_capacity
        FROM services
        WHERE id = NEW.service_id;

        SELECT COUNT(*)
          INTO current_count
        FROM appointments
        WHERE service_id = NEW.service_id
          AND `day` = NEW.`day`
          AND slot = NEW.slot
          AND status IN ('booked', 'checked_in', 'completed');

        IF slot_capacity IS NOT NULL
           AND current_count >= slot_capacity THEN
            SIGNAL SQLSTATE '45000'
              SET MESSAGE_TEXT = 'slot capacity exceeded';
        END IF;
    END IF;
END$$

-- A completed ticket cannot be reopened.
CREATE TRIGGER trg_ticket_done_final
BEFORE UPDATE ON tickets
FOR EACH ROW
BEGIN
    IF OLD.status = 'done' AND NEW.status <> 'done' THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = 'a finished ticket cannot be reopened';
    END IF;
END$$

-- Audit log is append-only.
CREATE TRIGGER trg_audit_no_update
BEFORE UPDATE ON audit_log
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'audit_log is append-only';
END$$

CREATE TRIGGER trg_audit_no_delete
BEFORE DELETE ON audit_log
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'audit_log is append-only';
END$$

DELIMITER ;

-- Visit reporting view.
CREATE OR REPLACE VIEW v_visit_detail AS
SELECT
    v.id AS visit_id,
    v.`day`,
    v.service_id,
    s.code AS service_code,
    s.name AS service_name,
    v.patient_id,
    p.sex,
    p.barangay,
    p.birthdate,
    t.appointment_id,
    ROUND(
      TIMESTAMPDIFF(
        MICROSECOND,
        STR_TO_DATE(t.created_at, '%Y-%m-%d %H:%i:%s'),
        STR_TO_DATE(t.called_at, '%Y-%m-%d %H:%i:%s')
      ) / 60000000,
      2
    ) AS wait_min,
    ROUND(
      TIMESTAMPDIFF(
        MICROSECOND,
        STR_TO_DATE(t.called_at, '%Y-%m-%d %H:%i:%s'),
        STR_TO_DATE(t.finished_at, '%Y-%m-%d %H:%i:%s')
      ) / 60000000,
      2
    ) AS service_min
FROM visits v
JOIN services s ON s.id = v.service_id
JOIN patients p ON p.id = v.patient_id
LEFT JOIN tickets t ON t.id = v.ticket_id;

CREATE OR REPLACE VIEW v_daily_summary AS
SELECT
    `day`,
    service_id,
    COUNT(*) AS visits,
    ROUND(AVG(wait_min), 1) AS avg_wait_min
FROM v_visit_detail
GROUP BY `day`, service_id;