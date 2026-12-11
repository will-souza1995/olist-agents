BEGIN;

CREATE TABLE IF NOT EXISTS staging.olist_customers_dataset (
    source_file_id              BIGINT NOT NULL,
    source_row_number           BIGINT NOT NULL,
    validation_status           TEXT NOT NULL DEFAULT 'pending'
                                    CHECK (validation_status IN ('pending', 'valid', 'warning', 'invalid')),
    validation_errors           JSONB NOT NULL DEFAULT '[]'::JSONB
                                    CHECK (jsonb_typeof(validation_errors) = 'array'),
    validated_at                TIMESTAMPTZ,
    customer_id                 TEXT,
    customer_unique_id          TEXT,
    customer_zip_code_prefix    TEXT,
    customer_city               TEXT,
    customer_state              TEXT,
    PRIMARY KEY (source_file_id, source_row_number),
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES raw.olist_customers_dataset (source_file_id, source_row_number) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS staging.olist_geolocation_dataset (
    source_file_id                  BIGINT NOT NULL,
    source_row_number               BIGINT NOT NULL,
    validation_status               TEXT NOT NULL DEFAULT 'pending'
                                        CHECK (validation_status IN ('pending', 'valid', 'warning', 'invalid')),
    validation_errors               JSONB NOT NULL DEFAULT '[]'::JSONB
                                        CHECK (jsonb_typeof(validation_errors) = 'array'),
    validated_at                    TIMESTAMPTZ,
    geolocation_zip_code_prefix     TEXT,
    geolocation_lat                 NUMERIC,
    geolocation_lng                 NUMERIC,
    geolocation_city                TEXT,
    geolocation_state               TEXT,
    PRIMARY KEY (source_file_id, source_row_number),
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES raw.olist_geolocation_dataset (source_file_id, source_row_number) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS staging.olist_order_items_dataset (
    source_file_id              BIGINT NOT NULL,
    source_row_number           BIGINT NOT NULL,
    validation_status           TEXT NOT NULL DEFAULT 'pending'
                                    CHECK (validation_status IN ('pending', 'valid', 'warning', 'invalid')),
    validation_errors           JSONB NOT NULL DEFAULT '[]'::JSONB
                                    CHECK (jsonb_typeof(validation_errors) = 'array'),
    validated_at                TIMESTAMPTZ,
    order_id                    TEXT,
    order_item_id               INTEGER,
    product_id                  TEXT,
    seller_id                   TEXT,
    shipping_limit_date         TIMESTAMP WITHOUT TIME ZONE,
    price                       NUMERIC,
    freight_value               NUMERIC,
    PRIMARY KEY (source_file_id, source_row_number),
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES raw.olist_order_items_dataset (source_file_id, source_row_number) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS staging.olist_order_payments_dataset (
    source_file_id              BIGINT NOT NULL,
    source_row_number           BIGINT NOT NULL,
    validation_status           TEXT NOT NULL DEFAULT 'pending'
                                    CHECK (validation_status IN ('pending', 'valid', 'warning', 'invalid')),
    validation_errors           JSONB NOT NULL DEFAULT '[]'::JSONB
                                    CHECK (jsonb_typeof(validation_errors) = 'array'),
    validated_at                TIMESTAMPTZ,
    order_id                    TEXT,
    payment_sequential          INTEGER,
    payment_type                TEXT,
    payment_installments        INTEGER,
    payment_value               NUMERIC,
    PRIMARY KEY (source_file_id, source_row_number),
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES raw.olist_order_payments_dataset (source_file_id, source_row_number) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS staging.olist_order_reviews_dataset (
    source_file_id              BIGINT NOT NULL,
    source_row_number           BIGINT NOT NULL,
    validation_status           TEXT NOT NULL DEFAULT 'pending'
                                    CHECK (validation_status IN ('pending', 'valid', 'warning', 'invalid')),
    validation_errors           JSONB NOT NULL DEFAULT '[]'::JSONB
                                    CHECK (jsonb_typeof(validation_errors) = 'array'),
    validated_at                TIMESTAMPTZ,
    review_id                   TEXT,
    order_id                    TEXT,
    review_score                SMALLINT,
    review_comment_title        TEXT,
    review_comment_message      TEXT,
    review_creation_date        TIMESTAMP WITHOUT TIME ZONE,
    review_answer_timestamp     TIMESTAMP WITHOUT TIME ZONE,
    PRIMARY KEY (source_file_id, source_row_number),
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES raw.olist_order_reviews_dataset (source_file_id, source_row_number) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS staging.olist_orders_dataset (
    source_file_id                      BIGINT NOT NULL,
    source_row_number                   BIGINT NOT NULL,
    validation_status                   TEXT NOT NULL DEFAULT 'pending'
                                            CHECK (validation_status IN ('pending', 'valid', 'warning', 'invalid')),
    validation_errors                   JSONB NOT NULL DEFAULT '[]'::JSONB
                                            CHECK (jsonb_typeof(validation_errors) = 'array'),
    validated_at                        TIMESTAMPTZ,
    order_id                            TEXT,
    customer_id                         TEXT,
    order_status                        TEXT,
    order_purchase_timestamp            TIMESTAMP WITHOUT TIME ZONE,
    order_approved_at                   TIMESTAMP WITHOUT TIME ZONE,
    order_delivered_carrier_date        TIMESTAMP WITHOUT TIME ZONE,
    order_delivered_customer_date       TIMESTAMP WITHOUT TIME ZONE,
    order_estimated_delivery_date       TIMESTAMP WITHOUT TIME ZONE,
    PRIMARY KEY (source_file_id, source_row_number),
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES raw.olist_orders_dataset (source_file_id, source_row_number) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS staging.olist_products_dataset (
    source_file_id                  BIGINT NOT NULL,
    source_row_number               BIGINT NOT NULL,
    validation_status               TEXT NOT NULL DEFAULT 'pending'
                                        CHECK (validation_status IN ('pending', 'valid', 'warning', 'invalid')),
    validation_errors               JSONB NOT NULL DEFAULT '[]'::JSONB
                                        CHECK (jsonb_typeof(validation_errors) = 'array'),
    validated_at                    TIMESTAMPTZ,
    product_id                      TEXT,
    product_category_name            TEXT,
    product_name_lenght             INTEGER,
    product_description_lenght      INTEGER,
    product_photos_qty               INTEGER,
    product_weight_g                 INTEGER,
    product_length_cm                INTEGER,
    product_height_cm                INTEGER,
    product_width_cm                 INTEGER,
    PRIMARY KEY (source_file_id, source_row_number),
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES raw.olist_products_dataset (source_file_id, source_row_number) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS staging.olist_sellers_dataset (
    source_file_id              BIGINT NOT NULL,
    source_row_number           BIGINT NOT NULL,
    validation_status           TEXT NOT NULL DEFAULT 'pending'
                                    CHECK (validation_status IN ('pending', 'valid', 'warning', 'invalid')),
    validation_errors           JSONB NOT NULL DEFAULT '[]'::JSONB
                                    CHECK (jsonb_typeof(validation_errors) = 'array'),
    validated_at                TIMESTAMPTZ,
    seller_id                   TEXT,
    seller_zip_code_prefix      TEXT,
    seller_city                 TEXT,
    seller_state                TEXT,
    PRIMARY KEY (source_file_id, source_row_number),
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES raw.olist_sellers_dataset (source_file_id, source_row_number) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS staging.product_category_name_translation (
    source_file_id                  BIGINT NOT NULL,
    source_row_number               BIGINT NOT NULL,
    validation_status               TEXT NOT NULL DEFAULT 'pending'
                                        CHECK (validation_status IN ('pending', 'valid', 'warning', 'invalid')),
    validation_errors               JSONB NOT NULL DEFAULT '[]'::JSONB
                                        CHECK (jsonb_typeof(validation_errors) = 'array'),
    validated_at                    TIMESTAMPTZ,
    product_category_name            TEXT,
    product_category_name_english    TEXT,
    PRIMARY KEY (source_file_id, source_row_number),
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES raw.product_category_name_translation (source_file_id, source_row_number) ON DELETE RESTRICT
);

COMMENT ON COLUMN staging.olist_products_dataset.product_name_lenght IS
    'Nome original do CSV; a grafia nao e corrigida nesta camada.';
COMMENT ON COLUMN staging.olist_products_dataset.product_description_lenght IS
    'Nome original do CSV; a grafia nao e corrigida nesta camada.';

COMMIT;
