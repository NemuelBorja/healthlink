-- 001_baseline.sql
-- Healthlink MySQL 8.4.13 baseline schema

CREATE DATABASE IF NOT EXISTS healthlink
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

USE healthlink;

CREATE TABLE IF NOT EXISTS users (
    id BIGINT NOT NULL AUTO_INCREMENT,
    username VARCHAR(100) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    full_name VARCHAR(255) NOT NULL,
    role VARCHAR(20) NOT NULL,
    active TINYINT NOT NULL DEFAULT 1,
    PRIMARY KEY (id),
    UNIQUE KEY uq_users_username (username),
    CONSTRAINT ck_users_role
      CHECK (role IN ('admin', 'staff'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS centers (
    id BIGINT NOT NULL AUTO_INCREMENT,
    code VARCHAR(50) NOT NULL,
    name VARCHAR(255) NOT NULL,
    barangay VARCHAR(150) NOT NULL,
    address VARCHAR(500) NOT NULL DEFAULT '',
    contact VARCHAR(100) NOT NULL DEFAULT '',
    operating_hours VARCHAR(100) NOT NULL DEFAULT '08:00–17:00',
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    created_at VARCHAR(40) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_centers_code (code),
    CONSTRAINT ck_centers_status
      CHECK (status IN ('active', 'inactive'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS module_catalog (
    id VARCHAR(100) NOT NULL,
    name VARCHAR(255) NOT NULL,
    description TEXT NOT NULL,
    category VARCHAR(100) NOT NULL,
    dependencies VARCHAR(1000) NOT NULL DEFAULT '',
    active TINYINT NOT NULL DEFAULT 1,
    PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS center_modules (
    center_id BIGINT NOT NULL,
    module_id VARCHAR(100) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'installed',
    config VARCHAR(4000) NOT NULL DEFAULT '{}',
    installed_at VARCHAR(40) NOT NULL,
    PRIMARY KEY (center_id, module_id),
    CONSTRAINT fk_center_modules_center
      FOREIGN KEY (center_id) REFERENCES centers(id),
    CONSTRAINT fk_center_modules_module
      FOREIGN KEY (module_id) REFERENCES module_catalog(id),
    CONSTRAINT ck_center_modules_status
      CHECK (status IN ('installed', 'disabled'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS services (
    id BIGINT NOT NULL AUTO_INCREMENT,
    code VARCHAR(50) NOT NULL,
    name VARCHAR(255) NOT NULL,
    open_time VARCHAR(20) NOT NULL,
    close_time VARCHAR(20) NOT NULL,
    slot_minutes INT NOT NULL,
    capacity_per_slot INT NOT NULL,
    active TINYINT NOT NULL DEFAULT 1,
    PRIMARY KEY (id),
    UNIQUE KEY uq_services_code (code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS availability (
    service_id BIGINT NOT NULL,
    `day` VARCHAR(10) NOT NULL,
    status VARCHAR(20) NOT NULL,
    note TEXT,
    PRIMARY KEY (service_id, `day`),
    CONSTRAINT fk_availability_service
      FOREIGN KEY (service_id) REFERENCES services(id),
    CONSTRAINT ck_availability_status
      CHECK (status IN ('open', 'limited', 'closed'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS advisories (
    id BIGINT NOT NULL AUTO_INCREMENT,
    title VARCHAR(255) NOT NULL,
    body TEXT NOT NULL,
    kind VARCHAR(20) NOT NULL,
    status VARCHAR(20) NOT NULL,
    valid_on VARCHAR(10) NOT NULL,
    created_by BIGINT NULL,
    created_at VARCHAR(40) NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT fk_advisories_user
      FOREIGN KEY (created_by) REFERENCES users(id),
    CONSTRAINT ck_advisories_kind
      CHECK (kind IN ('notice', 'urgent')),
    CONSTRAINT ck_advisories_status
      CHECK (status IN ('draft', 'published', 'withdrawn'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS patients (
    id BIGINT NOT NULL AUTO_INCREMENT,
    patient_no VARCHAR(50) NOT NULL,
    full_name VARCHAR(255) NOT NULL,
    birthdate VARCHAR(10) NOT NULL,
    sex VARCHAR(30),
    barangay VARCHAR(150),
    mobile VARCHAR(20) NOT NULL,
    guardian VARCHAR(255),
    created_at VARCHAR(40) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_patients_patient_no (patient_no),
    UNIQUE KEY uq_patients_name_birthdate (full_name, birthdate)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS appointments (
    id BIGINT NOT NULL AUTO_INCREMENT,
    ref VARCHAR(100) NOT NULL,
    patient_id BIGINT NOT NULL,
    service_id BIGINT NOT NULL,
    `day` VARCHAR(10) NOT NULL,
    slot VARCHAR(30) NOT NULL,
    status VARCHAR(30) NOT NULL,
    created_at VARCHAR(40) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_appointments_ref (ref),
    KEY ix_appt (service_id, `day`, slot),
    CONSTRAINT fk_appointments_patient
      FOREIGN KEY (patient_id) REFERENCES patients(id),
    CONSTRAINT fk_appointments_service
      FOREIGN KEY (service_id) REFERENCES services(id),
    CONSTRAINT ck_appointments_status
      CHECK (status IN (
        'booked', 'checked_in', 'completed', 'cancelled', 'no_show'
      ))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS tickets (
    id BIGINT NOT NULL AUTO_INCREMENT,
    code VARCHAR(100) NOT NULL,
    service_id BIGINT NOT NULL,
    `day` VARCHAR(10) NOT NULL,
    seq INT NOT NULL,
    patient_id BIGINT NOT NULL,
    appointment_id BIGINT NULL,
    status VARCHAR(20) NOT NULL,
    counter VARCHAR(100),
    created_at VARCHAR(40) NOT NULL,
    called_at VARCHAR(40),
    finished_at VARCHAR(40),
    PRIMARY KEY (id),
    UNIQUE KEY uq_tickets_service_day_seq (service_id, `day`, seq),
    CONSTRAINT fk_tickets_service
      FOREIGN KEY (service_id) REFERENCES services(id),
    CONSTRAINT fk_tickets_patient
      FOREIGN KEY (patient_id) REFERENCES patients(id),
    CONSTRAINT fk_tickets_appointment
      FOREIGN KEY (appointment_id) REFERENCES appointments(id),
    CONSTRAINT ck_tickets_status
      CHECK (status IN ('waiting', 'called', 'done', 'skipped'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS visits (
    id BIGINT NOT NULL AUTO_INCREMENT,
    patient_id BIGINT NOT NULL,
    service_id BIGINT NOT NULL,
    `day` VARCHAR(10) NOT NULL,
    ticket_id BIGINT NULL,
    handled_by BIGINT NULL,
    remarks TEXT,
    PRIMARY KEY (id),
    CONSTRAINT fk_visits_patient
      FOREIGN KEY (patient_id) REFERENCES patients(id),
    CONSTRAINT fk_visits_service
      FOREIGN KEY (service_id) REFERENCES services(id),
    CONSTRAINT fk_visits_ticket
      FOREIGN KEY (ticket_id) REFERENCES tickets(id),
    CONSTRAINT fk_visits_user
      FOREIGN KEY (handled_by) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS sms_outbox (
    id BIGINT NOT NULL AUTO_INCREMENT,
    patient_id BIGINT NULL,
    mobile VARCHAR(20) NOT NULL,
    event VARCHAR(100) NOT NULL,
    message TEXT NOT NULL,
    status VARCHAR(30) NOT NULL,
    created_at VARCHAR(40) NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT fk_sms_outbox_patient
      FOREIGN KEY (patient_id) REFERENCES patients(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS audit_log (
    id BIGINT NOT NULL AUTO_INCREMENT,
    user_id BIGINT NULL,
    action VARCHAR(255) NOT NULL,
    entity VARCHAR(100),
    entity_id BIGINT,
    `at` VARCHAR(40) NOT NULL,
    PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;