BEGIN;

-- Composite unique indexes let the new audit tables enforce that the archive,
-- source file, checksum, and RAW import run all describe the same source.
CREATE UNIQUE INDEX uq_raw_import_run_id_archive_sha256
    ON raw.import_run (run_id, archive_sha256);

CREATE UNIQUE INDEX uq_raw_source_file_identity
    ON raw.source_file (source_file_id, source_file_name, source_sha256);

CREATE UNIQUE INDEX uq_raw_import_file_run_source_identity
    ON raw.import_file_run (run_id, source_file_name, source_file_id, source_sha256);

CREATE TABLE staging.transform_run (
    transform_run_id       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    raw_import_run_id      BIGINT NOT NULL,
    archive_sha256         CHAR(64) NOT NULL
                               CHECK (archive_sha256 ~ '^[0-9a-f]{64}$'),
    contract_version       TEXT NOT NULL CHECK (length(btrim(contract_version)) > 0),
    contract_sha256        CHAR(64) NOT NULL
                               CHECK (contract_sha256 ~ '^[0-9a-f]{64}$'),
    code_fingerprint       TEXT NOT NULL CHECK (length(btrim(code_fingerprint)) > 0),
    run_status             TEXT NOT NULL
                               CHECK (run_status IN ('running', 'succeeded', 'partial', 'failed')),
    attempt_count          INTEGER NOT NULL DEFAULT 1 CHECK (attempt_count BETWEEN 1 AND 1000),
    expected_file_count    INTEGER NOT NULL CHECK (expected_file_count >= 0),
    source_record_count    BIGINT NOT NULL DEFAULT 0 CHECK (source_record_count >= 0),
    processed_count        BIGINT NOT NULL DEFAULT 0 CHECK (processed_count >= 0),
    valid_count            BIGINT NOT NULL DEFAULT 0 CHECK (valid_count >= 0),
    warning_count          BIGINT NOT NULL DEFAULT 0 CHECK (warning_count >= 0),
    invalid_count          BIGINT NOT NULL DEFAULT 0 CHECK (invalid_count >= 0),
    started_at             TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_attempt_at        TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at            TIMESTAMPTZ,
    failure_class          TEXT CHECK (failure_class IS NULL OR
                               failure_class IN ('technical', 'infrastructure', 'configuration')),
    error_code             TEXT CHECK (error_code IS NULL OR
                               error_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    CONSTRAINT fk_transform_run_raw_import_archive
        FOREIGN KEY (raw_import_run_id, archive_sha256)
        REFERENCES raw.import_run (run_id, archive_sha256) ON DELETE RESTRICT,
    CONSTRAINT uq_transform_run_contract_code
        UNIQUE (raw_import_run_id, contract_sha256, code_fingerprint),
    CHECK (processed_count = valid_count + warning_count + invalid_count),
    CHECK (processed_count <= source_record_count),
    CHECK (last_attempt_at >= started_at),
    CHECK (finished_at IS NULL OR finished_at >= last_attempt_at)
);

-- Parent key used by the composite FK below; uniqueness makes each file row
-- addressable by transformation run + RAW import run.
CREATE UNIQUE INDEX uq_transform_run_parent_identity
    ON staging.transform_run (transform_run_id, raw_import_run_id);

CREATE TABLE staging.transform_file_run (
    transform_run_id       BIGINT NOT NULL,
    raw_import_run_id      BIGINT NOT NULL,
    source_file_id         BIGINT NOT NULL,
    source_file_name       TEXT NOT NULL,
    source_sha256          CHAR(64) NOT NULL
                               CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    target_table           TEXT NOT NULL
                               CHECK (target_table IN (
                                   'olist_customers_dataset',
                                   'olist_geolocation_dataset',
                                   'olist_order_items_dataset',
                                   'olist_order_payments_dataset',
                                   'olist_order_reviews_dataset',
                                   'olist_orders_dataset',
                                   'olist_products_dataset',
                                   'olist_sellers_dataset',
                                   'product_category_name_translation'
                               )),
    file_status            TEXT NOT NULL
                               CHECK (file_status IN ('pending', 'running', 'succeeded', 'partial', 'failed')),
    attempt_count          INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count BETWEEN 0 AND 1000),
    expected_count         BIGINT NOT NULL CHECK (expected_count >= 0),
    processed_count        BIGINT NOT NULL DEFAULT 0 CHECK (processed_count >= 0),
    valid_count            BIGINT NOT NULL DEFAULT 0 CHECK (valid_count >= 0),
    warning_count          BIGINT NOT NULL DEFAULT 0 CHECK (warning_count >= 0),
    invalid_count          BIGINT NOT NULL DEFAULT 0 CHECK (invalid_count >= 0),
    started_at             TIMESTAMPTZ,
    finished_at            TIMESTAMPTZ,
    failure_class          TEXT CHECK (failure_class IS NULL OR
                               failure_class IN ('technical', 'infrastructure', 'configuration')),
    error_code             TEXT CHECK (error_code IS NULL OR
                               error_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    PRIMARY KEY (transform_run_id, source_file_id),
    CONSTRAINT uq_transform_file_run_name UNIQUE (transform_run_id, source_file_name),
    CONSTRAINT fk_transform_file_run_parent
        FOREIGN KEY (transform_run_id, raw_import_run_id)
        REFERENCES staging.transform_run (transform_run_id, raw_import_run_id) ON DELETE RESTRICT,
    CONSTRAINT fk_transform_file_run_raw_file
        FOREIGN KEY (source_file_id, source_file_name, source_sha256)
        REFERENCES raw.source_file (source_file_id, source_file_name, source_sha256) ON DELETE RESTRICT,
    CONSTRAINT fk_transform_file_run_import_file
        FOREIGN KEY (raw_import_run_id, source_file_name, source_file_id, source_sha256)
        REFERENCES raw.import_file_run (run_id, source_file_name, source_file_id, source_sha256)
        ON DELETE RESTRICT,
    CHECK (processed_count = valid_count + warning_count + invalid_count),
    CHECK (processed_count <= expected_count),
    CHECK (finished_at IS NULL OR (started_at IS NOT NULL AND finished_at >= started_at))
);

CREATE TABLE staging.transform_batch (
    transform_run_id       BIGINT NOT NULL,
    source_file_id         BIGINT NOT NULL,
    batch_number           INTEGER NOT NULL CHECK (batch_number > 0),
    source_row_start       BIGINT NOT NULL CHECK (source_row_start > 0),
    source_row_end         BIGINT NOT NULL,
    expected_count         BIGINT NOT NULL CHECK (expected_count > 0),
    processed_count        BIGINT NOT NULL DEFAULT 0 CHECK (processed_count >= 0),
    valid_count            BIGINT NOT NULL DEFAULT 0 CHECK (valid_count >= 0),
    warning_count          BIGINT NOT NULL DEFAULT 0 CHECK (warning_count >= 0),
    invalid_count          BIGINT NOT NULL DEFAULT 0 CHECK (invalid_count >= 0),
    batch_status           TEXT NOT NULL
                               CHECK (batch_status IN ('pending', 'running', 'committed', 'failed')),
    attempt_count          INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count BETWEEN 0 AND 1000),
    started_at             TIMESTAMPTZ,
    finished_at            TIMESTAMPTZ,
    failure_class          TEXT CHECK (failure_class IS NULL OR
                               failure_class IN ('technical', 'infrastructure', 'configuration')),
    error_code             TEXT CHECK (error_code IS NULL OR
                               error_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    PRIMARY KEY (transform_run_id, source_file_id, batch_number),
    CONSTRAINT fk_transform_batch_file
        FOREIGN KEY (transform_run_id, source_file_id)
        REFERENCES staging.transform_file_run (transform_run_id, source_file_id) ON DELETE RESTRICT,
    CONSTRAINT uq_transform_batch_range
        UNIQUE (transform_run_id, source_file_id, source_row_start, source_row_end),
    CHECK (source_row_end >= source_row_start),
    CHECK (expected_count = source_row_end - source_row_start + 1),
    CHECK (processed_count = valid_count + warning_count + invalid_count),
    CHECK (processed_count <= expected_count),
    CHECK (finished_at IS NULL OR (started_at IS NOT NULL AND finished_at >= started_at)),
    CHECK (batch_status <> 'committed' OR
           (started_at IS NOT NULL AND finished_at IS NOT NULL AND processed_count = expected_count))
);

CREATE INDEX idx_transform_run_status_started
    ON staging.transform_run (run_status, started_at);
CREATE INDEX idx_transform_file_run_status
    ON staging.transform_file_run (transform_run_id, file_status);
CREATE INDEX idx_transform_batch_status
    ON staging.transform_batch (transform_run_id, source_file_id, batch_status);

COMMENT ON TABLE staging.transform_run IS
    'Execução lógica versionada da transformação de uma importação RAW.';
COMMENT ON TABLE staging.transform_file_run IS
    'Estado e reconciliação por arquivo da execução RAW de origem.';
COMMENT ON TABLE staging.transform_batch IS
    'Checkpoint de uma faixa inclusiva de source_row_number; committed deve ser atômico com as linhas STAGING.';

COMMIT;
