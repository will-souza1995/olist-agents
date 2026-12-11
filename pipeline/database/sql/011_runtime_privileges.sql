-- Runtime role grants. Apply only as the migration owner after migrations 001-010.
-- The NOLOGIN group roles are provisioned by an administrator separately.
DO $preflight$
DECLARE role_name TEXT;
BEGIN
    FOREACH role_name IN ARRAY ARRAY[
        'olist_consumer_ro', 'olist_ingestion', 'olist_transformer',
        'olist_promoter', 'olist_release_approver', 'olist_migration_admin'
    ] LOOP
        IF NOT EXISTS (
            SELECT 1 FROM pg_roles
             WHERE rolname = role_name AND NOT rolcanlogin AND NOT rolsuper
               AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication
               AND NOT rolbypassrls
        ) THEN
            RAISE EXCEPTION 'Required restricted NOLOGIN group role is missing or overprivileged: %', role_name;
        END IF;
    END LOOP;
END;
$preflight$;

-- Public is not an application role. Consumers see only release-filtered views.
REVOKE ALL ON SCHEMA raw, staging, curated FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA raw, staging, curated FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA raw, staging, curated FROM PUBLIC;
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA raw, staging, curated FROM PUBLIC;

GRANT USAGE ON SCHEMA curated TO olist_consumer_ro;
GRANT SELECT ON curated.active_release_context TO olist_consumer_ro;
DO $views$
DECLARE view_row RECORD;
BEGIN
    FOR view_row IN
        SELECT table_schema, table_name FROM information_schema.views
         WHERE table_schema = 'curated'
           AND left(table_name, 7) = 'active_'
    LOOP
        EXECUTE format('GRANT SELECT ON %I.%I TO olist_consumer_ro',
                       view_row.table_schema, view_row.table_name);
    END LOOP;
END;
$views$;

GRANT USAGE ON SCHEMA raw TO olist_ingestion;
GRANT SELECT, INSERT ON raw.import_run, raw.source_file, raw.import_file_run TO olist_ingestion;
GRANT UPDATE ON raw.import_run, raw.import_file_run TO olist_ingestion;
GRANT SELECT, INSERT ON
    raw.olist_customers_dataset, raw.olist_geolocation_dataset,
    raw.olist_order_items_dataset, raw.olist_order_payments_dataset,
    raw.olist_order_reviews_dataset, raw.olist_orders_dataset,
    raw.olist_products_dataset, raw.olist_sellers_dataset,
    raw.product_category_name_translation TO olist_ingestion;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA raw TO olist_ingestion;

GRANT USAGE ON SCHEMA raw, staging TO olist_transformer;
GRANT SELECT ON ALL TABLES IN SCHEMA raw TO olist_transformer;
GRANT SELECT, INSERT ON
    staging.olist_customers_dataset, staging.olist_geolocation_dataset,
    staging.olist_order_items_dataset, staging.olist_order_payments_dataset,
    staging.olist_order_reviews_dataset, staging.olist_orders_dataset,
    staging.olist_products_dataset, staging.olist_sellers_dataset,
    staging.product_category_name_translation TO olist_transformer;
GRANT SELECT, INSERT, UPDATE ON
    staging.transform_run, staging.transform_file_run, staging.transform_batch
    TO olist_transformer;
GRANT DELETE ON staging.transform_batch TO olist_transformer;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA staging TO olist_transformer;

GRANT USAGE ON SCHEMA raw, staging, curated TO olist_promoter;
GRANT SELECT ON ALL TABLES IN SCHEMA raw, staging TO olist_promoter;
GRANT SELECT, INSERT, UPDATE ON curated.promotion_run, curated.promotion_table_run
    TO olist_promoter;
GRANT SELECT, INSERT ON
    curated.customers, curated.sellers, curated.product_categories,
    curated.products, curated.orders, curated.order_items,
    curated.order_payments, curated.order_reviews, curated.geolocation,
    curated.dataset_release TO olist_promoter;
GRANT USAGE, SELECT ON SEQUENCE curated.promotion_run_promotion_run_id_seq,
    curated.dataset_release_release_id_seq TO olist_promoter;
GRANT EXECUTE ON FUNCTION curated.validate_release(BIGINT) TO olist_promoter;

GRANT USAGE ON SCHEMA curated TO olist_release_approver;
GRANT SELECT ON curated.dataset_release, curated.active_release, curated.release_event
    TO olist_release_approver;
GRANT EXECUTE ON FUNCTION curated.activate_release(TEXT, BIGINT, TEXT),
    curated.rollback_release(TEXT, TEXT) TO olist_release_approver;

-- Migration administration is deliberately performed by the object owner/DBA.
-- This role receives schema/table rights for operational inspection, but not
-- membership in application roles and not SUPERUSER/CREATEROLE attributes.
GRANT USAGE, CREATE ON SCHEMA raw, staging, curated TO olist_migration_admin;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA raw, staging, curated TO olist_migration_admin;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA raw, staging, curated TO olist_migration_admin;
GRANT USAGE, CREATE ON SCHEMA migration_control TO olist_migration_admin;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA migration_control TO olist_migration_admin;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA migration_control TO olist_migration_admin;
