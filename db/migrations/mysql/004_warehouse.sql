-- 004_warehouse.sql
-- Star-schema warehouse for ETL/BI. Run after 003_performance_indexes.sql.
-- Lives in the same MySQL database as the operational tables (dim_/fact_/etl_ prefixes do not clash).

USE healthlink;

CREATE TABLE IF NOT EXISTS dim_date (
    date_key INT NOT NULL,
    full_date VARCHAR(10) NOT NULL,
    `year` INT, `month` INT, month_label VARCHAR(7), `day` INT,
    weekday INT, weekday_name VARCHAR(3), is_weekend TINYINT,
    PRIMARY KEY (date_key),
    UNIQUE KEY uq_dim_date_full (full_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS dim_service (
    service_key BIGINT NOT NULL,
    service_id BIGINT NOT NULL,
    code VARCHAR(50), name VARCHAR(255),
    PRIMARY KEY (service_key),
    UNIQUE KEY uq_dim_service_id (service_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS dim_patient (
    patient_key BIGINT NOT NULL,
    patient_id BIGINT NOT NULL,
    sex VARCHAR(30), age_group VARCHAR(10), barangay VARCHAR(150),
    PRIMARY KEY (patient_key),
    UNIQUE KEY uq_dim_patient_id (patient_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS dim_center (
    center_key BIGINT NOT NULL,
    center_id BIGINT NOT NULL,
    code VARCHAR(50), name VARCHAR(255), barangay VARCHAR(150),
    PRIMARY KEY (center_key),
    UNIQUE KEY uq_dim_center_id (center_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS fact_visits (
    visit_id BIGINT NOT NULL,
    date_key INT NOT NULL, service_key BIGINT NOT NULL,
    patient_key BIGINT NOT NULL, center_key BIGINT NOT NULL,
    via_appointment TINYINT NOT NULL,
    wait_min DOUBLE NULL, service_min DOUBLE NULL,
    PRIMARY KEY (visit_id),
    KEY ix_fv_date (date_key), KEY ix_fv_service (service_key),
    CONSTRAINT fk_fv_date FOREIGN KEY (date_key) REFERENCES dim_date(date_key),
    CONSTRAINT fk_fv_service FOREIGN KEY (service_key) REFERENCES dim_service(service_key),
    CONSTRAINT fk_fv_patient FOREIGN KEY (patient_key) REFERENCES dim_patient(patient_key),
    CONSTRAINT fk_fv_center FOREIGN KEY (center_key) REFERENCES dim_center(center_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS fact_appointments (
    appointment_id BIGINT NOT NULL,
    date_key INT NOT NULL, service_key BIGINT NOT NULL,
    patient_key BIGINT NOT NULL, center_key BIGINT NOT NULL,
    status VARCHAR(30) NOT NULL, is_no_show TINYINT NOT NULL,
    PRIMARY KEY (appointment_id),
    KEY ix_fa_date (date_key),
    CONSTRAINT fk_fa_date FOREIGN KEY (date_key) REFERENCES dim_date(date_key),
    CONSTRAINT fk_fa_service FOREIGN KEY (service_key) REFERENCES dim_service(service_key),
    CONSTRAINT fk_fa_patient FOREIGN KEY (patient_key) REFERENCES dim_patient(patient_key),
    CONSTRAINT fk_fa_center FOREIGN KEY (center_key) REFERENCES dim_center(center_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS etl_runs (
    id BIGINT NOT NULL AUTO_INCREMENT,
    started_at VARCHAR(40), finished_at VARCHAR(40), seconds DOUBLE, summary LONGTEXT,
    PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS etl_rejects (
    id BIGINT NOT NULL AUTO_INCREMENT,
    run_id BIGINT, source VARCHAR(30), source_id BIGINT, reason VARCHAR(255), `at` VARCHAR(40),
    PRIMARY KEY (id), KEY ix_rej_run (run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
