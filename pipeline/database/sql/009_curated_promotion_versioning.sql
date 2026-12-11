BEGIN;

DO $guard$
DECLARE
    table_name TEXT;
    row_count BIGINT;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'customers', 'sellers', 'product_categories', 'products', 'orders',
        'order_items', 'order_payments', 'order_reviews', 'geolocation'
    ] LOOP
        EXECUTE format('SELECT count(*) FROM curated.%I', table_name) INTO row_count;
        IF row_count <> 0 THEN
            RAISE EXCEPTION '009 requires empty curated.%; found % rows', table_name, row_count;
        END IF;
    END LOOP;
END;
$guard$;

ALTER TABLE curated.promotion_run
    ADD CONSTRAINT uq_promotion_transform UNIQUE (promotion_run_id, transform_run_id);

DO $migration$
DECLARE
    table_name TEXT;
    constraint_name TEXT;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'customers', 'sellers', 'product_categories', 'products', 'orders',
        'order_items', 'order_payments', 'order_reviews', 'geolocation'
    ] LOOP
        EXECUTE format('ALTER TABLE curated.%I ADD COLUMN promotion_run_id BIGINT', table_name);
        EXECUTE format('ALTER TABLE curated.%I ADD COLUMN transform_run_id BIGINT', table_name);
    END LOOP;
    -- Remove cross-table dependencies before replacing any referenced keys.
    FOR constraint_name IN
        SELECT c.conname || '|' || c.conrelid::regclass::text
          FROM pg_constraint c
         WHERE c.contype = 'f'
           AND c.conrelid IN (
               'curated.customers'::regclass, 'curated.sellers'::regclass,
               'curated.product_categories'::regclass, 'curated.products'::regclass,
               'curated.orders'::regclass, 'curated.order_items'::regclass,
               'curated.order_payments'::regclass, 'curated.order_reviews'::regclass,
               'curated.geolocation'::regclass
           )
    LOOP
        EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', split_part(constraint_name, '|', 2), split_part(constraint_name, '|', 1));
    END LOOP;
    FOREACH table_name IN ARRAY ARRAY[
        'customers', 'sellers', 'product_categories', 'products', 'orders',
        'order_items', 'order_payments', 'order_reviews', 'geolocation'
    ] LOOP
        FOR constraint_name IN
            SELECT conname FROM pg_constraint
             WHERE conrelid = format('curated.%I', table_name)::regclass
               AND contype IN ('p', 'u')
        LOOP
            EXECUTE format('ALTER TABLE curated.%I DROP CONSTRAINT %I', table_name, constraint_name);
        END LOOP;
        EXECUTE format('ALTER TABLE curated.%I ALTER COLUMN promotion_run_id SET NOT NULL', table_name);
        EXECUTE format('ALTER TABLE curated.%I ALTER COLUMN transform_run_id SET NOT NULL', table_name);
    END LOOP;
END;
$migration$;

ALTER TABLE curated.customers ADD CONSTRAINT pk_customers PRIMARY KEY (promotion_run_id, customer_id);
ALTER TABLE curated.sellers ADD CONSTRAINT pk_sellers PRIMARY KEY (promotion_run_id, seller_id);
ALTER TABLE curated.product_categories ADD CONSTRAINT pk_product_categories PRIMARY KEY (promotion_run_id, product_category_name);
ALTER TABLE curated.products ADD CONSTRAINT pk_products PRIMARY KEY (promotion_run_id, product_id);
ALTER TABLE curated.orders ADD CONSTRAINT pk_orders PRIMARY KEY (promotion_run_id, order_id);
ALTER TABLE curated.order_items ADD CONSTRAINT pk_order_items PRIMARY KEY (promotion_run_id, order_id, order_item_id);
ALTER TABLE curated.order_payments ADD CONSTRAINT pk_order_payments PRIMARY KEY (promotion_run_id, order_id, payment_sequential);
ALTER TABLE curated.order_reviews ADD CONSTRAINT pk_order_reviews PRIMARY KEY (promotion_run_id, review_id, order_id);
ALTER TABLE curated.geolocation ADD CONSTRAINT pk_geolocation PRIMARY KEY (promotion_run_id, source_file_id, source_row_number);

DO $fk$
DECLARE
    table_name TEXT;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'customers', 'sellers', 'product_categories', 'products', 'orders',
        'order_items', 'order_payments', 'order_reviews', 'geolocation'
    ] LOOP
        EXECUTE format('ALTER TABLE curated.%I ADD CONSTRAINT %I FOREIGN KEY (promotion_run_id, transform_run_id) REFERENCES curated.promotion_run (promotion_run_id, transform_run_id) ON DELETE RESTRICT',
                       table_name, 'fk_' || table_name || '_promotion_transform');
    END LOOP;
END;
$fk$;

ALTER TABLE curated.customers ADD CONSTRAINT uq_customers_origin UNIQUE (promotion_run_id, source_file_id, source_row_number);
ALTER TABLE curated.sellers ADD CONSTRAINT uq_sellers_origin UNIQUE (promotion_run_id, source_file_id, source_row_number);
ALTER TABLE curated.products ADD CONSTRAINT uq_products_origin UNIQUE (promotion_run_id, source_file_id, source_row_number);
ALTER TABLE curated.orders ADD CONSTRAINT uq_orders_origin UNIQUE (promotion_run_id, source_file_id, source_row_number);
ALTER TABLE curated.order_items ADD CONSTRAINT uq_order_items_origin UNIQUE (promotion_run_id, source_file_id, source_row_number);
ALTER TABLE curated.order_payments ADD CONSTRAINT uq_order_payments_origin UNIQUE (promotion_run_id, source_file_id, source_row_number);
ALTER TABLE curated.order_reviews ADD CONSTRAINT uq_order_reviews_origin UNIQUE (promotion_run_id, source_file_id, source_row_number);

ALTER TABLE curated.customers ADD CONSTRAINT fk_customers_staging FOREIGN KEY (transform_run_id, source_file_id, source_row_number) REFERENCES staging.olist_customers_dataset (transform_run_id, source_file_id, source_row_number) ON DELETE RESTRICT;
ALTER TABLE curated.sellers ADD CONSTRAINT fk_sellers_staging FOREIGN KEY (transform_run_id, source_file_id, source_row_number) REFERENCES staging.olist_sellers_dataset (transform_run_id, source_file_id, source_row_number) ON DELETE RESTRICT;
ALTER TABLE curated.products ADD CONSTRAINT fk_products_staging FOREIGN KEY (transform_run_id, source_file_id, source_row_number) REFERENCES staging.olist_products_dataset (transform_run_id, source_file_id, source_row_number) ON DELETE RESTRICT;
ALTER TABLE curated.orders ADD CONSTRAINT fk_orders_staging FOREIGN KEY (transform_run_id, source_file_id, source_row_number) REFERENCES staging.olist_orders_dataset (transform_run_id, source_file_id, source_row_number) ON DELETE RESTRICT;
ALTER TABLE curated.order_items ADD CONSTRAINT fk_order_items_staging FOREIGN KEY (transform_run_id, source_file_id, source_row_number) REFERENCES staging.olist_order_items_dataset (transform_run_id, source_file_id, source_row_number) ON DELETE RESTRICT;
ALTER TABLE curated.order_payments ADD CONSTRAINT fk_order_payments_staging FOREIGN KEY (transform_run_id, source_file_id, source_row_number) REFERENCES staging.olist_order_payments_dataset (transform_run_id, source_file_id, source_row_number) ON DELETE RESTRICT;
ALTER TABLE curated.order_reviews ADD CONSTRAINT fk_order_reviews_staging FOREIGN KEY (transform_run_id, source_file_id, source_row_number) REFERENCES staging.olist_order_reviews_dataset (transform_run_id, source_file_id, source_row_number) ON DELETE RESTRICT;
ALTER TABLE curated.geolocation ADD CONSTRAINT fk_geolocation_staging FOREIGN KEY (transform_run_id, source_file_id, source_row_number) REFERENCES staging.olist_geolocation_dataset (transform_run_id, source_file_id, source_row_number) ON DELETE RESTRICT;
ALTER TABLE curated.product_categories ADD CONSTRAINT fk_categories_staging FOREIGN KEY (transform_run_id, translation_source_file_id, translation_source_row_number) REFERENCES staging.product_category_name_translation (transform_run_id, source_file_id, source_row_number) ON DELETE RESTRICT;

ALTER TABLE curated.products ADD CONSTRAINT fk_products_category FOREIGN KEY (promotion_run_id, product_category_name) REFERENCES curated.product_categories (promotion_run_id, product_category_name) ON DELETE RESTRICT;
ALTER TABLE curated.orders ADD CONSTRAINT fk_orders_customer FOREIGN KEY (promotion_run_id, customer_id) REFERENCES curated.customers (promotion_run_id, customer_id) ON DELETE RESTRICT;
ALTER TABLE curated.order_items ADD CONSTRAINT fk_items_order FOREIGN KEY (promotion_run_id, order_id) REFERENCES curated.orders (promotion_run_id, order_id) ON DELETE RESTRICT;
ALTER TABLE curated.order_items ADD CONSTRAINT fk_items_product FOREIGN KEY (promotion_run_id, product_id) REFERENCES curated.products (promotion_run_id, product_id) ON DELETE RESTRICT;
ALTER TABLE curated.order_items ADD CONSTRAINT fk_items_seller FOREIGN KEY (promotion_run_id, seller_id) REFERENCES curated.sellers (promotion_run_id, seller_id) ON DELETE RESTRICT;
ALTER TABLE curated.order_payments ADD CONSTRAINT fk_payments_order FOREIGN KEY (promotion_run_id, order_id) REFERENCES curated.orders (promotion_run_id, order_id) ON DELETE RESTRICT;
ALTER TABLE curated.order_reviews ADD CONSTRAINT fk_reviews_order FOREIGN KEY (promotion_run_id, order_id) REFERENCES curated.orders (promotion_run_id, order_id) ON DELETE RESTRICT;

CREATE INDEX idx_customers_promotion_customer ON curated.customers (promotion_run_id, customer_id);
CREATE INDEX idx_sellers_promotion_seller ON curated.sellers (promotion_run_id, seller_id);
CREATE INDEX idx_products_promotion_category ON curated.products (promotion_run_id, product_category_name);
CREATE INDEX idx_orders_promotion_customer_time ON curated.orders (promotion_run_id, customer_id, order_purchase_timestamp);
CREATE INDEX idx_orders_promotion_status_time ON curated.orders (promotion_run_id, order_status, order_purchase_timestamp);
CREATE INDEX idx_items_promotion_product ON curated.order_items (promotion_run_id, product_id);
CREATE INDEX idx_items_promotion_seller ON curated.order_items (promotion_run_id, seller_id);
CREATE INDEX idx_payments_promotion_order ON curated.order_payments (promotion_run_id, order_id);
CREATE INDEX idx_reviews_promotion_order ON curated.order_reviews (promotion_run_id, order_id);
CREATE INDEX idx_geolocation_promotion_zip ON curated.geolocation (promotion_run_id, geolocation_zip_code_prefix);

COMMENT ON COLUMN curated.geolocation.geolocation_zip_code_prefix IS 'Atributo de consulta, nunca chave única; geolocalização não é deduplicada.';
COMMIT;
