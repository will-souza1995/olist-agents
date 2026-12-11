BEGIN;

DO $guard$
DECLARE
    table_name TEXT;
    row_count BIGINT;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'olist_customers_dataset', 'olist_geolocation_dataset',
        'olist_order_items_dataset', 'olist_order_payments_dataset',
        'olist_order_reviews_dataset', 'olist_orders_dataset',
        'olist_products_dataset', 'olist_sellers_dataset',
        'product_category_name_translation'
    ] LOOP
        EXECUTE format('SELECT count(*) FROM staging.%I', table_name) INTO row_count;
        IF row_count <> 0 THEN
            RAISE EXCEPTION '008 requires empty staging.%; found % rows', table_name, row_count;
        END IF;
    END LOOP;
END;
$guard$;

DO $guard_curated$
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
            RAISE EXCEPTION '008 requires empty curated.%; found % rows', table_name, row_count;
        END IF;
    END LOOP;
END;
$guard_curated$;

-- CURATED is empty at this point, but its bootstrap foreign keys depend on
-- the old STAGING primary-key indexes. Migration 009 recreates them with the
-- versioned keys after adding promotion/transform identity to CURATED.
DO $drop_curated_refs$
DECLARE
    constraint_row RECORD;
BEGIN
    FOR constraint_row IN
        SELECT c.conrelid::regclass AS table_ref, c.conname
          FROM pg_constraint c
         WHERE c.contype = 'f'
           AND c.conrelid IN (
               'curated.customers'::regclass, 'curated.sellers'::regclass,
               'curated.product_categories'::regclass, 'curated.products'::regclass,
               'curated.orders'::regclass, 'curated.order_items'::regclass,
               'curated.order_payments'::regclass, 'curated.order_reviews'::regclass,
               'curated.geolocation'::regclass
           )
           AND c.confrelid IN (
               'staging.olist_customers_dataset'::regclass,
               'staging.olist_geolocation_dataset'::regclass,
               'staging.olist_order_items_dataset'::regclass,
               'staging.olist_order_payments_dataset'::regclass,
               'staging.olist_order_reviews_dataset'::regclass,
               'staging.olist_orders_dataset'::regclass,
               'staging.olist_products_dataset'::regclass,
               'staging.olist_sellers_dataset'::regclass,
               'staging.product_category_name_translation'::regclass
           )
    LOOP
        EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', constraint_row.table_ref, constraint_row.conname);
    END LOOP;
END;
$drop_curated_refs$;

DO $migration$
DECLARE
    table_name TEXT;
    constraint_name TEXT;
    cols TEXT[] := ARRAY['source_file_id', 'source_row_number'];
    attnums SMALLINT[];
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'olist_customers_dataset', 'olist_geolocation_dataset',
        'olist_order_items_dataset', 'olist_order_payments_dataset',
        'olist_order_reviews_dataset', 'olist_orders_dataset',
        'olist_products_dataset', 'olist_sellers_dataset',
        'product_category_name_translation'
    ] LOOP
        EXECUTE format('ALTER TABLE staging.%I ADD COLUMN transform_run_id BIGINT', table_name);
        SELECT array_agg(a.attnum::smallint ORDER BY u.ord)
          INTO attnums
          FROM unnest(cols) WITH ORDINALITY u(col, ord)
          JOIN pg_attribute a ON a.attrelid = format('staging.%I', table_name)::regclass
                             AND a.attname = u.col AND NOT a.attisdropped;

        FOR constraint_name IN
            SELECT c.conname
              FROM pg_constraint c
             WHERE c.conrelid = format('staging.%I', table_name)::regclass
               AND c.contype IN ('p', 'u')
               AND c.conkey = attnums
        LOOP
            EXECUTE format('ALTER TABLE staging.%I DROP CONSTRAINT %I', table_name, constraint_name);
        END LOOP;

        EXECUTE format('ALTER TABLE staging.%I ALTER COLUMN transform_run_id SET NOT NULL', table_name);
        EXECUTE format('ALTER TABLE staging.%I ADD CONSTRAINT %I PRIMARY KEY (transform_run_id, source_file_id, source_row_number)',
                       table_name, 'pk_' || table_name || '_transform_origin');
        EXECUTE format('ALTER TABLE staging.%I ADD CONSTRAINT %I FOREIGN KEY (transform_run_id, source_file_id) REFERENCES staging.transform_file_run (transform_run_id, source_file_id) ON DELETE RESTRICT',
                       table_name, 'fk_' || table_name || '_transform_file');
        EXECUTE format('CREATE INDEX %I ON staging.%I (source_file_id, source_row_number)',
                       'idx_' || table_name || '_source_origin', table_name);
    END LOOP;
END;
$migration$;

COMMENT ON COLUMN staging.olist_customers_dataset.transform_run_id IS
    'Identifica a versão da transformação que produziu esta linha STAGING.';
COMMIT;
