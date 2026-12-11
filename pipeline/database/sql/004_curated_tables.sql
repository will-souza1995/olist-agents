BEGIN;

CREATE TABLE IF NOT EXISTS curated.customers (
    customer_id                 TEXT PRIMARY KEY,
    customer_unique_id          TEXT,
    customer_zip_code_prefix    VARCHAR(5),
    customer_city               TEXT,
    customer_state              VARCHAR(2),
    source_file_id              BIGINT NOT NULL,
    source_row_number           BIGINT NOT NULL,
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES staging.olist_customers_dataset (source_file_id, source_row_number) ON DELETE RESTRICT,
    UNIQUE (source_file_id, source_row_number)
);

CREATE TABLE IF NOT EXISTS curated.sellers (
    seller_id                   TEXT PRIMARY KEY,
    seller_zip_code_prefix      VARCHAR(5),
    seller_city                 TEXT,
    seller_state                VARCHAR(2),
    source_file_id              BIGINT NOT NULL,
    source_row_number           BIGINT NOT NULL,
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES staging.olist_sellers_dataset (source_file_id, source_row_number) ON DELETE RESTRICT,
    UNIQUE (source_file_id, source_row_number)
);

CREATE TABLE IF NOT EXISTS curated.product_categories (
    product_category_name               TEXT PRIMARY KEY,
    product_category_name_english       TEXT,
    translation_source_file_id          BIGINT,
    translation_source_row_number       BIGINT,
    FOREIGN KEY (translation_source_file_id, translation_source_row_number)
        REFERENCES staging.product_category_name_translation (source_file_id, source_row_number) ON DELETE RESTRICT,
    CHECK (
        (translation_source_file_id IS NULL AND translation_source_row_number IS NULL)
        OR (translation_source_file_id IS NOT NULL AND translation_source_row_number IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS curated.products (
    product_id                      TEXT PRIMARY KEY,
    product_category_name            TEXT,
    product_name_length              INTEGER,
    product_description_length       INTEGER,
    product_photos_qty               INTEGER,
    product_weight_g                 INTEGER,
    product_length_cm                INTEGER,
    product_height_cm                INTEGER,
    product_width_cm                 INTEGER,
    source_file_id                   BIGINT NOT NULL,
    source_row_number                BIGINT NOT NULL,
    FOREIGN KEY (product_category_name)
        REFERENCES curated.product_categories (product_category_name) ON DELETE RESTRICT,
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES staging.olist_products_dataset (source_file_id, source_row_number) ON DELETE RESTRICT,
    UNIQUE (source_file_id, source_row_number)
);

COMMENT ON COLUMN curated.products.product_name_length IS
    'Mapeado explicitamente de staging.product_name_lenght; nome de origem preservado em RAW/STAGING.';
COMMENT ON COLUMN curated.products.product_description_length IS
    'Mapeado explicitamente de staging.product_description_lenght; nome de origem preservado em RAW/STAGING.';

CREATE TABLE IF NOT EXISTS curated.orders (
    order_id                            TEXT PRIMARY KEY,
    customer_id                         TEXT NOT NULL,
    order_status                        TEXT NOT NULL,
    order_purchase_timestamp            TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    order_approved_at                   TIMESTAMP WITHOUT TIME ZONE,
    order_delivered_carrier_date        TIMESTAMP WITHOUT TIME ZONE,
    order_delivered_customer_date       TIMESTAMP WITHOUT TIME ZONE,
    order_estimated_delivery_date       TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    source_file_id                      BIGINT NOT NULL,
    source_row_number                   BIGINT NOT NULL,
    FOREIGN KEY (customer_id) REFERENCES curated.customers (customer_id) ON DELETE RESTRICT,
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES staging.olist_orders_dataset (source_file_id, source_row_number) ON DELETE RESTRICT,
    UNIQUE (source_file_id, source_row_number)
);

CREATE TABLE IF NOT EXISTS curated.order_items (
    order_id                    TEXT NOT NULL,
    order_item_id               INTEGER NOT NULL,
    product_id                  TEXT NOT NULL,
    seller_id                   TEXT NOT NULL,
    shipping_limit_date         TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    price                       NUMERIC NOT NULL,
    freight_value               NUMERIC NOT NULL,
    source_file_id              BIGINT NOT NULL,
    source_row_number           BIGINT NOT NULL,
    PRIMARY KEY (order_id, order_item_id),
    FOREIGN KEY (order_id) REFERENCES curated.orders (order_id) ON DELETE RESTRICT,
    FOREIGN KEY (product_id) REFERENCES curated.products (product_id) ON DELETE RESTRICT,
    FOREIGN KEY (seller_id) REFERENCES curated.sellers (seller_id) ON DELETE RESTRICT,
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES staging.olist_order_items_dataset (source_file_id, source_row_number) ON DELETE RESTRICT,
    UNIQUE (source_file_id, source_row_number)
);

CREATE TABLE IF NOT EXISTS curated.order_payments (
    order_id                    TEXT NOT NULL,
    payment_sequential          INTEGER NOT NULL,
    payment_type                TEXT NOT NULL,
    payment_installments        INTEGER NOT NULL,
    payment_value               NUMERIC NOT NULL,
    source_file_id              BIGINT NOT NULL,
    source_row_number           BIGINT NOT NULL,
    PRIMARY KEY (order_id, payment_sequential),
    FOREIGN KEY (order_id) REFERENCES curated.orders (order_id) ON DELETE RESTRICT,
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES staging.olist_order_payments_dataset (source_file_id, source_row_number) ON DELETE RESTRICT,
    UNIQUE (source_file_id, source_row_number)
);

CREATE TABLE IF NOT EXISTS curated.order_reviews (
    review_id                   TEXT NOT NULL,
    order_id                    TEXT NOT NULL,
    review_score                SMALLINT NOT NULL,
    review_comment_title        TEXT,
    review_comment_message      TEXT,
    review_creation_date        TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    review_answer_timestamp     TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    source_file_id              BIGINT NOT NULL,
    source_row_number           BIGINT NOT NULL,
    PRIMARY KEY (review_id, order_id),
    FOREIGN KEY (order_id) REFERENCES curated.orders (order_id) ON DELETE RESTRICT,
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES staging.olist_order_reviews_dataset (source_file_id, source_row_number) ON DELETE RESTRICT,
    UNIQUE (source_file_id, source_row_number)
);

CREATE TABLE IF NOT EXISTS curated.geolocation (
    source_file_id                  BIGINT NOT NULL,
    source_row_number               BIGINT NOT NULL,
    geolocation_zip_code_prefix     VARCHAR(5) NOT NULL,
    geolocation_lat                 NUMERIC NOT NULL,
    geolocation_lng                 NUMERIC NOT NULL,
    geolocation_city                TEXT NOT NULL,
    geolocation_state               VARCHAR(2) NOT NULL,
    PRIMARY KEY (source_file_id, source_row_number),
    FOREIGN KEY (source_file_id, source_row_number)
        REFERENCES staging.olist_geolocation_dataset (source_file_id, source_row_number) ON DELETE RESTRICT
);

COMMIT;
