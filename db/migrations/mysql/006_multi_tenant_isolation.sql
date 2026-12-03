-- 006_multi_tenant_isolation.sql
-- Healthlink multi-tenant ownership and role migration.
-- Requires migrations 001-005 and MySQL 8.0.16+ (CHECK constraints enforced).
-- ONE-TIME MIGRATION: apply to a database that has not already had 006 applied.
-- Stop the Flask application before running this migration.
-- The application must set @healthlink_tenant_id and @healthlink_super on
-- each connection before tenant-owned writes. When no tenant context is set,
-- inserts/updates/deletes are limited to the first (legacy/default) center so
-- the existing seed tooling remains usable for the original center.

USE healthlink;

-- ---------------------------------------------------------------------
-- 1. Ensure there is a default center for legacy rows.
-- ---------------------------------------------------------------------
INSERT INTO centers
    (code, name, barangay, address, contact, operating_hours, status, created_at)
SELECT
    'HEALTHLINK-DEFAULT', 'Paso de Blas Health Station', 'Paso de Blas',
    '', '', '08:00–17:00', 'active', NOW()
WHERE NOT EXISTS (SELECT 1 FROM centers);

SET @legacy_center_id = (SELECT MIN(id) FROM centers);

-- ---------------------------------------------------------------------
-- 2. Migrate users. IMPORTANT: drop the old CHECK before changing values.
--    This is the fix for MySQL error 3819 (ck_users_role).
-- ---------------------------------------------------------------------
ALTER TABLE users
    ADD COLUMN center_id BIGINT NULL AFTER role;

ALTER TABLE users
    DROP CHECK ck_users_role;

UPDATE users
SET role = 'super_admin', center_id = NULL
WHERE role = 'admin';

UPDATE users
SET role = 'center_admin', center_id = @legacy_center_id
WHERE role = 'manager';

UPDATE users
SET center_id = @legacy_center_id
WHERE role = 'staff' AND center_id IS NULL;

ALTER TABLE users
    ADD CONSTRAINT ck_users_role
        CHECK (role IN ('super_admin', 'center_admin', 'staff')),
    ADD CONSTRAINT fk_users_center
        FOREIGN KEY (center_id) REFERENCES centers(id),
    ADD CONSTRAINT ck_users_center_role
        CHECK (
            (role = 'super_admin' AND center_id IS NULL)
            OR
            (role IN ('center_admin', 'staff') AND center_id IS NOT NULL)
        ),
    ADD KEY ix_users_center_role (center_id, role, active);

-- ---------------------------------------------------------------------
-- 3. Add tenant ownership to operational tables and backfill legacy data.
-- ---------------------------------------------------------------------
ALTER TABLE services      ADD COLUMN tenant_id BIGINT NULL;
ALTER TABLE availability  ADD COLUMN tenant_id BIGINT NULL;
ALTER TABLE advisories    ADD COLUMN tenant_id BIGINT NULL;
ALTER TABLE patients      ADD COLUMN tenant_id BIGINT NULL;
ALTER TABLE appointments  ADD COLUMN tenant_id BIGINT NULL;
ALTER TABLE tickets       ADD COLUMN tenant_id BIGINT NULL;
ALTER TABLE visits        ADD COLUMN tenant_id BIGINT NULL;
ALTER TABLE sms_outbox    ADD COLUMN tenant_id BIGINT NULL;
ALTER TABLE audit_log     ADD COLUMN tenant_id BIGINT NULL;

UPDATE services      SET tenant_id = @legacy_center_id WHERE tenant_id IS NULL;
UPDATE availability  SET tenant_id = @legacy_center_id WHERE tenant_id IS NULL;
UPDATE advisories    SET tenant_id = @legacy_center_id WHERE tenant_id IS NULL;
UPDATE patients      SET tenant_id = @legacy_center_id WHERE tenant_id IS NULL;
UPDATE appointments  SET tenant_id = @legacy_center_id WHERE tenant_id IS NULL;
UPDATE tickets       SET tenant_id = @legacy_center_id WHERE tenant_id IS NULL;
UPDATE visits        SET tenant_id = @legacy_center_id WHERE tenant_id IS NULL;
UPDATE sms_outbox    SET tenant_id = @legacy_center_id WHERE tenant_id IS NULL;
-- Audit rows may legitimately be platform-wide (NULL tenant).
UPDATE audit_log     SET tenant_id = @legacy_center_id WHERE tenant_id IS NULL;

-- ---------------------------------------------------------------------
-- 4. Enforce center ownership and tenant-aware uniqueness/indexes.
-- ---------------------------------------------------------------------
ALTER TABLE services
    MODIFY tenant_id BIGINT NOT NULL,
    DROP INDEX uq_services_code,
    ADD CONSTRAINT fk_services_tenant FOREIGN KEY (tenant_id) REFERENCES centers(id),
    ADD UNIQUE KEY uq_services_tenant_code (tenant_id, code);

ALTER TABLE availability
    MODIFY tenant_id BIGINT NOT NULL,
    ADD CONSTRAINT fk_availability_tenant FOREIGN KEY (tenant_id) REFERENCES centers(id),
    ADD KEY ix_availability_tenant_day (tenant_id, `day`);

ALTER TABLE advisories
    MODIFY tenant_id BIGINT NOT NULL,
    ADD CONSTRAINT fk_advisories_tenant FOREIGN KEY (tenant_id) REFERENCES centers(id),
    ADD KEY ix_advisories_tenant_day (tenant_id, status, valid_on);

ALTER TABLE patients
    MODIFY tenant_id BIGINT NOT NULL,
    DROP INDEX uq_patients_patient_no,
    DROP INDEX uq_patients_name_birthdate,
    ADD CONSTRAINT fk_patients_tenant FOREIGN KEY (tenant_id) REFERENCES centers(id),
    ADD UNIQUE KEY uq_patients_tenant_no (tenant_id, patient_no),
    ADD UNIQUE KEY uq_patients_tenant_name_birthdate (tenant_id, full_name, birthdate),
    ADD KEY ix_patients_tenant_name (tenant_id, full_name);

ALTER TABLE appointments
    MODIFY tenant_id BIGINT NOT NULL,
    ADD CONSTRAINT fk_appointments_tenant FOREIGN KEY (tenant_id) REFERENCES centers(id),
    ADD KEY ix_appointments_tenant_day (tenant_id, `day`, status);

ALTER TABLE tickets
    MODIFY tenant_id BIGINT NOT NULL,
    ADD CONSTRAINT fk_tickets_tenant FOREIGN KEY (tenant_id) REFERENCES centers(id),
    ADD KEY ix_tickets_tenant_day (tenant_id, service_id, `day`, status);

ALTER TABLE visits
    MODIFY tenant_id BIGINT NOT NULL,
    ADD CONSTRAINT fk_visits_tenant FOREIGN KEY (tenant_id) REFERENCES centers(id),
    ADD KEY ix_visits_tenant_patient (tenant_id, patient_id, `day`);

ALTER TABLE sms_outbox
    MODIFY tenant_id BIGINT NOT NULL,
    ADD CONSTRAINT fk_sms_outbox_tenant FOREIGN KEY (tenant_id) REFERENCES centers(id),
    ADD KEY ix_sms_outbox_tenant_created (tenant_id, created_at);

ALTER TABLE audit_log
    MODIFY tenant_id BIGINT NULL,
    ADD CONSTRAINT fk_audit_log_tenant FOREIGN KEY (tenant_id) REFERENCES centers(id),
    ADD KEY ix_audit_log_tenant_id (tenant_id, id);

-- ---------------------------------------------------------------------
-- 5. Tenant write guards.
--    Always derive operational tenant_id from connection context; never
--    trust a client-supplied tenant_id. Validate related records on INSERT
--    and UPDATE. The existing trg_audit_no_update/delete triggers remain.
-- ---------------------------------------------------------------------
DELIMITER //

DROP TRIGGER IF EXISTS bi_services_tenant//
CREATE TRIGGER bi_services_tenant BEFORE INSERT ON services FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET NEW.tenant_id = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF NEW.tenant_id IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant context required';
    END IF;
END//

DROP TRIGGER IF EXISTS bu_services_tenant//
CREATE TRIGGER bu_services_tenant BEFORE UPDATE ON services FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    DECLARE v_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET v_tenant = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF OLD.tenant_id <> v_tenant OR NEW.tenant_id <> OLD.tenant_id THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bd_services_tenant//
CREATE TRIGGER bd_services_tenant BEFORE DELETE ON services FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    IF OLD.tenant_id <> COALESCE(@healthlink_tenant_id, v_default_tenant) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bi_availability_tenant//
CREATE TRIGGER bi_availability_tenant BEFORE INSERT ON availability FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET NEW.tenant_id = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF NEW.tenant_id IS NULL OR NOT EXISTS (
        SELECT 1 FROM services s WHERE s.id = NEW.service_id AND s.tenant_id = NEW.tenant_id
    ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Cross-tenant availability service';
    END IF;
END//

DROP TRIGGER IF EXISTS bu_availability_tenant//
CREATE TRIGGER bu_availability_tenant BEFORE UPDATE ON availability FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    DECLARE v_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET v_tenant = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF OLD.tenant_id <> v_tenant OR NEW.tenant_id <> OLD.tenant_id OR NOT EXISTS (
        SELECT 1 FROM services s WHERE s.id = NEW.service_id AND s.tenant_id = NEW.tenant_id
    ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership/reference violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bd_availability_tenant//
CREATE TRIGGER bd_availability_tenant BEFORE DELETE ON availability FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    IF OLD.tenant_id <> COALESCE(@healthlink_tenant_id, v_default_tenant) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bi_advisories_tenant//
CREATE TRIGGER bi_advisories_tenant BEFORE INSERT ON advisories FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET NEW.tenant_id = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF NEW.tenant_id IS NULL OR (NEW.created_by IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM users u WHERE u.id = NEW.created_by
          AND (u.center_id = NEW.tenant_id OR (u.role = 'super_admin' AND COALESCE(@healthlink_super, 0) = 1))
    )) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Cross-tenant advisory author';
    END IF;
END//

DROP TRIGGER IF EXISTS bu_advisories_tenant//
CREATE TRIGGER bu_advisories_tenant BEFORE UPDATE ON advisories FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    DECLARE v_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET v_tenant = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF OLD.tenant_id <> v_tenant OR NEW.tenant_id <> OLD.tenant_id OR
       (NEW.created_by IS NOT NULL AND NOT EXISTS (
          SELECT 1 FROM users u WHERE u.id = NEW.created_by
            AND (u.center_id = NEW.tenant_id OR (u.role = 'super_admin' AND COALESCE(@healthlink_super, 0) = 1))
       )) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership/reference violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bd_advisories_tenant//
CREATE TRIGGER bd_advisories_tenant BEFORE DELETE ON advisories FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    IF OLD.tenant_id <> COALESCE(@healthlink_tenant_id, v_default_tenant) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bi_patients_tenant//
CREATE TRIGGER bi_patients_tenant BEFORE INSERT ON patients FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET NEW.tenant_id = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF NEW.tenant_id IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant context required';
    END IF;
END//

DROP TRIGGER IF EXISTS bu_patients_tenant//
CREATE TRIGGER bu_patients_tenant BEFORE UPDATE ON patients FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    DECLARE v_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET v_tenant = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF OLD.tenant_id <> v_tenant OR NEW.tenant_id <> OLD.tenant_id THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bd_patients_tenant//
CREATE TRIGGER bd_patients_tenant BEFORE DELETE ON patients FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    IF OLD.tenant_id <> COALESCE(@healthlink_tenant_id, v_default_tenant) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bi_appointments_tenant//
CREATE TRIGGER bi_appointments_tenant BEFORE INSERT ON appointments FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET NEW.tenant_id = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF NEW.tenant_id IS NULL OR
       NOT EXISTS (SELECT 1 FROM patients p WHERE p.id = NEW.patient_id AND p.tenant_id = NEW.tenant_id) OR
       NOT EXISTS (SELECT 1 FROM services s WHERE s.id = NEW.service_id AND s.tenant_id = NEW.tenant_id) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Cross-tenant appointment reference';
    END IF;
END//

DROP TRIGGER IF EXISTS bu_appointments_tenant//
CREATE TRIGGER bu_appointments_tenant BEFORE UPDATE ON appointments FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    DECLARE v_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET v_tenant = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF OLD.tenant_id <> v_tenant OR NEW.tenant_id <> OLD.tenant_id OR
       NOT EXISTS (SELECT 1 FROM patients p WHERE p.id = NEW.patient_id AND p.tenant_id = NEW.tenant_id) OR
       NOT EXISTS (SELECT 1 FROM services s WHERE s.id = NEW.service_id AND s.tenant_id = NEW.tenant_id) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership/reference violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bd_appointments_tenant//
CREATE TRIGGER bd_appointments_tenant BEFORE DELETE ON appointments FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    IF OLD.tenant_id <> COALESCE(@healthlink_tenant_id, v_default_tenant) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bi_tickets_tenant//
CREATE TRIGGER bi_tickets_tenant BEFORE INSERT ON tickets FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET NEW.tenant_id = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF NEW.tenant_id IS NULL OR
       NOT EXISTS (SELECT 1 FROM patients p WHERE p.id = NEW.patient_id AND p.tenant_id = NEW.tenant_id) OR
       NOT EXISTS (SELECT 1 FROM services s WHERE s.id = NEW.service_id AND s.tenant_id = NEW.tenant_id) OR
       (NEW.appointment_id IS NOT NULL AND NOT EXISTS (
          SELECT 1 FROM appointments a WHERE a.id = NEW.appointment_id AND a.tenant_id = NEW.tenant_id
       )) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Cross-tenant ticket reference';
    END IF;
END//

DROP TRIGGER IF EXISTS bu_tickets_tenant//
CREATE TRIGGER bu_tickets_tenant BEFORE UPDATE ON tickets FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    DECLARE v_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET v_tenant = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF OLD.tenant_id <> v_tenant OR NEW.tenant_id <> OLD.tenant_id OR
       NOT EXISTS (SELECT 1 FROM patients p WHERE p.id = NEW.patient_id AND p.tenant_id = NEW.tenant_id) OR
       NOT EXISTS (SELECT 1 FROM services s WHERE s.id = NEW.service_id AND s.tenant_id = NEW.tenant_id) OR
       (NEW.appointment_id IS NOT NULL AND NOT EXISTS (
          SELECT 1 FROM appointments a WHERE a.id = NEW.appointment_id AND a.tenant_id = NEW.tenant_id
       )) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership/reference violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bd_tickets_tenant//
CREATE TRIGGER bd_tickets_tenant BEFORE DELETE ON tickets FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    IF OLD.tenant_id <> COALESCE(@healthlink_tenant_id, v_default_tenant) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bi_visits_tenant//
CREATE TRIGGER bi_visits_tenant BEFORE INSERT ON visits FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET NEW.tenant_id = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF NEW.tenant_id IS NULL OR
       NOT EXISTS (SELECT 1 FROM patients p WHERE p.id = NEW.patient_id AND p.tenant_id = NEW.tenant_id) OR
       NOT EXISTS (SELECT 1 FROM services s WHERE s.id = NEW.service_id AND s.tenant_id = NEW.tenant_id) OR
       (NEW.ticket_id IS NOT NULL AND NOT EXISTS (
          SELECT 1 FROM tickets t WHERE t.id = NEW.ticket_id AND t.tenant_id = NEW.tenant_id
       )) OR
       (NEW.handled_by IS NOT NULL AND NOT EXISTS (
          SELECT 1 FROM users u WHERE u.id = NEW.handled_by
            AND (u.center_id = NEW.tenant_id OR (u.role = 'super_admin' AND COALESCE(@healthlink_super, 0) = 1))
       )) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Cross-tenant visit reference';
    END IF;
END//

DROP TRIGGER IF EXISTS bu_visits_tenant//
CREATE TRIGGER bu_visits_tenant BEFORE UPDATE ON visits FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    DECLARE v_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET v_tenant = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF OLD.tenant_id <> v_tenant OR NEW.tenant_id <> OLD.tenant_id OR
       NOT EXISTS (SELECT 1 FROM patients p WHERE p.id = NEW.patient_id AND p.tenant_id = NEW.tenant_id) OR
       NOT EXISTS (SELECT 1 FROM services s WHERE s.id = NEW.service_id AND s.tenant_id = NEW.tenant_id) OR
       (NEW.ticket_id IS NOT NULL AND NOT EXISTS (
          SELECT 1 FROM tickets t WHERE t.id = NEW.ticket_id AND t.tenant_id = NEW.tenant_id
       )) OR
       (NEW.handled_by IS NOT NULL AND NOT EXISTS (
          SELECT 1 FROM users u WHERE u.id = NEW.handled_by
            AND (u.center_id = NEW.tenant_id OR (u.role = 'super_admin' AND COALESCE(@healthlink_super, 0) = 1))
       )) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership/reference violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bd_visits_tenant//
CREATE TRIGGER bd_visits_tenant BEFORE DELETE ON visits FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    IF OLD.tenant_id <> COALESCE(@healthlink_tenant_id, v_default_tenant) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bi_sms_outbox_tenant//
CREATE TRIGGER bi_sms_outbox_tenant BEFORE INSERT ON sms_outbox FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET NEW.tenant_id = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF NEW.tenant_id IS NULL OR (NEW.patient_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM patients p WHERE p.id = NEW.patient_id AND p.tenant_id = NEW.tenant_id
    )) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Cross-tenant SMS patient reference';
    END IF;
END//

DROP TRIGGER IF EXISTS bu_sms_outbox_tenant//
CREATE TRIGGER bu_sms_outbox_tenant BEFORE UPDATE ON sms_outbox FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    DECLARE v_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    SET v_tenant = COALESCE(@healthlink_tenant_id, v_default_tenant);
    IF OLD.tenant_id <> v_tenant OR NEW.tenant_id <> OLD.tenant_id OR
       (NEW.patient_id IS NOT NULL AND NOT EXISTS (
          SELECT 1 FROM patients p WHERE p.id = NEW.patient_id AND p.tenant_id = NEW.tenant_id
       )) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership/reference violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bd_sms_outbox_tenant//
CREATE TRIGGER bd_sms_outbox_tenant BEFORE DELETE ON sms_outbox FOR EACH ROW
BEGIN
    DECLARE v_default_tenant BIGINT;
    SELECT MIN(id) INTO v_default_tenant FROM centers;
    IF OLD.tenant_id <> COALESCE(@healthlink_tenant_id, v_default_tenant) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Tenant ownership violation';
    END IF;
END//

DROP TRIGGER IF EXISTS bi_audit_log_tenant//
CREATE TRIGGER bi_audit_log_tenant BEFORE INSERT ON audit_log FOR EACH ROW
BEGIN
    IF @healthlink_tenant_id IS NOT NULL THEN
        SET NEW.tenant_id = @healthlink_tenant_id;
    ELSEIF COALESCE(@healthlink_super, 0) <> 1 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Audit tenant context required';
    ELSE
        SET NEW.tenant_id = NULL;
    END IF;

    IF NEW.user_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM users u WHERE u.id = NEW.user_id
          AND (u.center_id <=> NEW.tenant_id OR (u.role = 'super_admin' AND COALESCE(@healthlink_super, 0) = 1))
    ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Cross-tenant audit user';
    END IF;
END//

DELIMITER ;

-- ---------------------------------------------------------------------
-- 6. Operational notes.
--    SELECT isolation is enforced by the Flask query layer; MySQL triggers
--    cannot filter SELECT rows. Keep the application DB account least-privilege
--    and do not expose direct table credentials to tenant users.
-- ---------------------------------------------------------------------
