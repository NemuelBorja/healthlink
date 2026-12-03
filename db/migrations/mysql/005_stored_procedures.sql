-- 005_stored_procedures.sql
-- Run after 004_warehouse.sql. Two business transactions as stored procedures (template delivery item 03).
-- Both run with the caller's privileges (SQL SECURITY INVOKER), never commit or roll back themselves (the caller owns the transaction),
-- and signal SQLSTATE 45000 with a readable message on a business-rule failure. Capacity is also enforced by trigger trg_appt_capacity.

USE healthlink;

DELIMITER $$

DROP PROCEDURE IF EXISTS sp_book_appointment$$
CREATE PROCEDURE sp_book_appointment(
    IN  p_ref          VARCHAR(100),
    IN  p_patient_id   BIGINT,
    IN  p_service_id   BIGINT,
    IN  p_day          VARCHAR(10),
    IN  p_slot         VARCHAR(30),
    IN  p_created_at   VARCHAR(40),
    OUT p_appointment_id BIGINT
)
    SQL SECURITY INVOKER
    MODIFIES SQL DATA
BEGIN
    DECLARE v_service BIGINT DEFAULT NULL;
    DECLARE v_existing INT DEFAULT 0;

    -- Lock the service row: concurrent bookings for the same service queue up here, so the capacity check in the trigger cannot race.
    SELECT id INTO v_service
      FROM services
     WHERE id = p_service_id AND active = 1
       FOR UPDATE;

    IF v_service IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'service not available';
    END IF;

    SELECT COUNT(*) INTO v_existing
      FROM appointments
     WHERE patient_id = p_patient_id
       AND service_id = p_service_id
       AND `day` = p_day
       AND status IN ('booked', 'checked_in');

    IF v_existing > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'patient already has a booking for this service and day';
    END IF;

    -- Trigger trg_appt_capacity raises 'slot capacity exceeded' when the slot is full.
    INSERT INTO appointments (ref, patient_id, service_id, `day`, slot, status, created_at)
    VALUES (p_ref, p_patient_id, p_service_id, p_day, p_slot, 'booked', p_created_at);

    SET p_appointment_id = LAST_INSERT_ID();
END$$

DROP PROCEDURE IF EXISTS sp_complete_ticket$$
CREATE PROCEDURE sp_complete_ticket(
    IN  p_ticket_id    BIGINT,
    IN  p_user_id      BIGINT,
    IN  p_finished_at  VARCHAR(40),
    OUT p_visit_id     BIGINT
)
    SQL SECURITY INVOKER
    MODIFIES SQL DATA
BEGIN
    DECLARE v_status  VARCHAR(20) DEFAULT NULL;
    DECLARE v_patient BIGINT DEFAULT NULL;
    DECLARE v_service BIGINT DEFAULT NULL;
    DECLARE v_day     VARCHAR(10) DEFAULT NULL;
    DECLARE v_appt    BIGINT DEFAULT NULL;

    -- Lock the ticket so two staff members cannot complete it twice.
    SELECT status, patient_id, service_id, `day`, appointment_id
      INTO v_status, v_patient, v_service, v_day, v_appt
      FROM tickets
     WHERE id = p_ticket_id
       FOR UPDATE;

    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'ticket not found';
    END IF;

    IF v_status <> 'called' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'only a called ticket can be completed';
    END IF;

    UPDATE tickets SET status = 'done', finished_at = p_finished_at WHERE id = p_ticket_id;

    INSERT INTO visits (patient_id, service_id, `day`, ticket_id, handled_by)
    VALUES (v_patient, v_service, v_day, p_ticket_id, p_user_id);

    SET p_visit_id = LAST_INSERT_ID();

    IF v_appt IS NOT NULL THEN
        UPDATE appointments SET status = 'completed' WHERE id = v_appt;
    END IF;
END$$

DELIMITER ;
