BEGIN;

CREATE TABLE IF NOT EXISTS raw.import_run (
    run_id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    archive_name            TEXT NOT NULL,
    archive_sha256          CHAR(64) NOT NULL
                                CHECK (archive_sha256 ~ '^[0-9a-f]{64}$'),
    run_status              TEXT NOT NULL
                                CHECK (run_status IN ('running', 'succeeded', 'partial', 'failed')),
    started_at              TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at             TIMESTAMPTZ,
    expected_file_count     INTEGER CHECK (expected_file_count >= 0),
    source_record_count     BIGINT CHECK (source_record_count >= 0),
    loaded_record_count     BIGINT CHECK (loaded_record_count >= 0),
    error_summary           TEXT,
    CHECK (finished_at IS NULL OR finished_at >= started_at)
);

CREATE TABLE IF NOT EXISTS raw.source_file (
    source_file_id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_file_name        TEXT NOT NULL,
    source_sha256           CHAR(64) NOT NULL
                                CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    source_uncompressed_size_bytes BIGINT CHECK (source_uncompressed_size_bytes >= 0),
    source_record_count     BIGINT NOT NULL CHECK (source_record_count >= 0),
    source_encoding         TEXT NOT NULL,
    source_delimiter        TEXT NOT NULL CHECK (length(source_delimiter) = 1),
    source_headers          JSONB NOT NULL
                                CHECK (jsonb_typeof(source_headers) = 'array'),
    registered_at           TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (source_file_name, source_sha256)
);

CREATE TABLE IF NOT EXISTS raw.import_file_run (
    run_id                  BIGINT NOT NULL
                                REFERENCES raw.import_run (run_id) ON DELETE RESTRICT,
    source_file_name        TEXT NOT NULL,
    source_file_id          BIGINT
                                REFERENCES raw.source_file (source_file_id) ON DELETE RESTRICT,
    source_sha256           CHAR(64)
                                CHECK (source_sha256 IS NULL OR source_sha256 ~ '^[0-9a-f]{64}$'),
    run_status              TEXT NOT NULL
                                CHECK (run_status IN ('pending', 'loading', 'loaded', 'skipped', 'failed')),
    source_record_count     BIGINT CHECK (source_record_count >= 0),
    loaded_record_count     BIGINT CHECK (loaded_record_count >= 0),
    started_at              TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at             TIMESTAMPTZ,
    error_summary           TEXT,
    PRIMARY KEY (run_id, source_file_name),
    CHECK (finished_at IS NULL OR finished_at >= started_at)
);

CREATE TABLE IF NOT EXISTS raw.olist_customers_dataset (
    source_file_id              BIGINT NOT NULL REFERENCES raw.source_file (source_file_id) ON DELETE RESTRICT,
    source_row_number           BIGINT NOT NULL CHECK (source_row_number > 0),
    ingested_at                 TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    customer_id                 TEXT NOT NULL,
    customer_unique_id          TEXT NOT NULL,
    customer_zip_code_prefix    TEXT NOT NULL,
    customer_city               TEXT NOT NULL,
    customer_state              TEXT NOT NULL,
    PRIMARY KEY (source_file_id, source_row_number)
);

CREATE TABLE IF NOT EXISTS raw.olist_geolocation_dataset (
    source_file_id                  BIGINT NOT NULL REFERENCES raw.source_file (source_file_id) ON DELETE RESTRICT,
    source_row_number               BIGINT NOT NULL CHECK (source_row_number > 0),
    ingested_at                     TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    geolocation_zip_code_prefix     TEXT NOT NULL,
    geolocation_lat                 TEXT NOT NULL,
    geolocation_lng                 TEXT NOT NULL,
    geolocation_city                TEXT NOT NULL,
    geolocation_state               TEXT NOT NULL,
    PRIMARY KEY (source_file_id, source_row_number)
);

CREATE TABLE IF NOT EXISTS raw.olist_order_items_dataset (
    source_file_id              BIGINT NOT NULL REFERENCES raw.source_file (source_file_id) ON DELETE RESTRICT,
    source_row_number           BIGINT NOT NULL CHECK (source_row_number > 0),
    ingested_at                 TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    order_id                    TEXT NOT NULL,
    order_item_id               TEXT NOT NULL,
    product_id                  TEXT NOT NULL,
    seller_id                   TEXT NOT NULL,
    shipping_limit_date         TEXT NOT NULL,
    price                       TEXT NOT NULL,
    freight_value               TEXT NOT NULL,
    PRIMARY KEY (source_file_id, source_row_number)
);

CREATE TABLE IF NOT EXISTS raw.olist_order_payments_dataset (
    source_file_id              BIGINT NOT NULL REFERENCES raw.source_file (source_file_id) ON DELETE RESTRICT,
    source_row_number           BIGINT NOT NULL CHECK (source_row_number > 0),
    ingested_at                 TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    order_id                    TEXT NOT NULL,
    payment_sequential          TEXT NOT NULL,
    payment_type                TEXT NOT NULL,
    payment_installments        TEXT NOT NULL,
    payment_value               TEXT NOT NULL,
    PRIMARY KEY (source_file_id, source_row_number)
);

CREATE TABLE IF NOT EXISTS raw.olist_order_reviews_dataset (
    source_file_id              BIGINT NOT NULL REFERENCES raw.source_file (source_file_id) ON DELETE RESTRICT,
    source_row_number           BIGINT NOT NULL CHECK (source_row_number > 0),
    ingested_at                 TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    review_id                   TEXT NOT NULL,
    order_id                    TEXT NOT NULL,
    review_score                TEXT NOT NULL,
    review_comment_title        TEXT NOT NULL,
    review_comment_message      TEXT NOT NULL,
    review_creation_date        TEXT NOT NULL,
    review_answer_timestamp     TEXT NOT NULL,
    PRIMARY KEY (source_file_id, source_row_number)
);

CREATE TABLE IF NOT EXISTS raw.olist_orders_dataset (
    source_file_id                      BIGINT NOT NULL REFERENCES raw.source_file (source_file_id) ON DELETE RESTRICT,
    source_row_number                   BIGINT NOT NULL CHECK (source_row_number > 0),
    ingested_at                         TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    order_id                            TEXT NOT NULL,
    customer_id                         TEXT NOT NULL,
    order_status                        TEXT NOT NULL,
    order_purchase_timestamp            TEXT NOT NULL,
    order_approved_at                   TEXT NOT NULL,
    order_delivered_carrier_date        TEXT NOT NULL,
    order_delivered_customer_date       TEXT NOT NULL,
    order_estimated_delivery_date       TEXT NOT NULL,
    PRIMARY KEY (source_file_id, source_row_number)
);

CREATE TABLE IF NOT EXISTS raw.olist_products_dataset (
    source_file_id                  BIGINT NOT NULL REFERENCES raw.source_file (source_file_id) ON DELETE RESTRICT,
    source_row_number               BIGINT NOT NULL CHECK (source_row_number > 0),
    ingested_at                     TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    product_id                      TEXT NOT NULL,
    product_category_name            TEXT NOT NULL,
    product_name_lenght             TEXT NOT NULL,
    product_description_lenght      TEXT NOT NULL,
    product_photos_qty               TEXT NOT NULL,
    product_weight_g                 TEXT NOT NULL,
    product_length_cm                TEXT NOT NULL,
    product_height_cm                TEXT NOT NULL,
    product_width_cm                 TEXT NOT NULL,
    PRIMARY KEY (source_file_id, source_row_number)
);

CREATE TABLE IF NOT EXISTS raw.olist_sellers_dataset (
    source_file_id              BIGINT NOT NULL REFERENCES raw.source_file (source_file_id) ON DELETE RESTRICT,
    source_row_number           BIGINT NOT NULL CHECK (source_row_number > 0),
    ingested_at                 TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    seller_id                   TEXT NOT NULL,
    seller_zip_code_prefix      TEXT NOT NULL,
    seller_city                 TEXT NOT NULL,
    seller_state                TEXT NOT NULL,
    PRIMARY KEY (source_file_id, source_row_number)
);

CREATE TABLE IF NOT EXISTS raw.product_category_name_translation (
    source_file_id                  BIGINT NOT NULL REFERENCES raw.source_file (source_file_id) ON DELETE RESTRICT,
    source_row_number               BIGINT NOT NULL CHECK (source_row_number > 0),
    ingested_at                     TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    product_category_name            TEXT NOT NULL,
    product_category_name_english    TEXT NOT NULL,
    PRIMARY KEY (source_file_id, source_row_number)
);

COMMIT;
