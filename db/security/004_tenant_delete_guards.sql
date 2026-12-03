-- Healthlink tenant delete guards.
-- Apply after migration 006 and the 17 insert/update tenant triggers.
-- The Flask app sets @healthlink_tenant_id for each tenant-scoped request.
-- Super Admin deletes remain scoped to the center selected for that request.
-- Direct SQL sessions without tenant context fail closed.

USE healthlink;

DELIMITER //

DROP TRIGGER IF EXISTS bd_services_tenant//
CREATE TRIGGER bd_services_tenant BEFORE DELETE ON services FOR EACH ROW
BEGIN
  IF @healthlink_tenant_id IS NULL OR OLD.tenant_id <> @healthlink_tenant_id THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Tenant ownership violation';
  END IF;
END//

DROP TRIGGER IF EXISTS bd_availability_tenant//
CREATE TRIGGER bd_availability_tenant BEFORE DELETE ON availability FOR EACH ROW
BEGIN
  IF @healthlink_tenant_id IS NULL OR OLD.tenant_id <> @healthlink_tenant_id THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Tenant ownership violation';
  END IF;
END//

DROP TRIGGER IF EXISTS bd_advisories_tenant//
CREATE TRIGGER bd_advisories_tenant BEFORE DELETE ON advisories FOR EACH ROW
BEGIN
  IF @healthlink_tenant_id IS NULL OR OLD.tenant_id <> @healthlink_tenant_id THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Tenant ownership violation';
  END IF;
END//

DROP TRIGGER IF EXISTS bd_patients_tenant//
CREATE TRIGGER bd_patients_tenant BEFORE DELETE ON patients FOR EACH ROW
BEGIN
  IF @healthlink_tenant_id IS NULL OR OLD.tenant_id <> @healthlink_tenant_id THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Tenant ownership violation';
  END IF;
END//

DROP TRIGGER IF EXISTS bd_appointments_tenant//
CREATE TRIGGER bd_appointments_tenant BEFORE DELETE ON appointments FOR EACH ROW
BEGIN
  IF @healthlink_tenant_id IS NULL OR OLD.tenant_id <> @healthlink_tenant_id THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Tenant ownership violation';
  END IF;
END//

DROP TRIGGER IF EXISTS bd_tickets_tenant//
CREATE TRIGGER bd_tickets_tenant BEFORE DELETE ON tickets FOR EACH ROW
BEGIN
  IF @healthlink_tenant_id IS NULL OR OLD.tenant_id <> @healthlink_tenant_id THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Tenant ownership violation';
  END IF;
END//

DROP TRIGGER IF EXISTS bd_visits_tenant//
CREATE TRIGGER bd_visits_tenant BEFORE DELETE ON visits FOR EACH ROW
BEGIN
  IF @healthlink_tenant_id IS NULL OR OLD.tenant_id <> @healthlink_tenant_id THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Tenant ownership violation';
  END IF;
END//

DROP TRIGGER IF EXISTS bd_sms_outbox_tenant//
CREATE TRIGGER bd_sms_outbox_tenant BEFORE DELETE ON sms_outbox FOR EACH ROW
BEGIN
  IF @healthlink_tenant_id IS NULL OR OLD.tenant_id <> @healthlink_tenant_id THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Tenant ownership violation';
  END IF;
END//

-- audit_log already has trg_audit_no_delete from migration 002; keep it.

DELIMITER ;

-- Verify the eight tenant delete guards; audit_log uses its existing immutable trigger.
SELECT TRIGGER_NAME, EVENT_OBJECT_TABLE, ACTION_TIMING, EVENT_MANIPULATION
FROM information_schema.TRIGGERS
WHERE TRIGGER_SCHEMA = DATABASE()
  AND TRIGGER_NAME LIKE 'bd\\_%\\_tenant'
ORDER BY EVENT_OBJECT_TABLE;
