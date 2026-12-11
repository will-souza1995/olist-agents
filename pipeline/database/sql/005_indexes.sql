BEGIN;

-- Orders: temporal analysis and common status/time filters.
CREATE INDEX IF NOT EXISTS idx_orders_purchase_timestamp
    ON curated.orders (order_purchase_timestamp);
CREATE INDEX IF NOT EXISTS idx_orders_status_purchase_timestamp
    ON curated.orders (order_status, order_purchase_timestamp);
CREATE INDEX IF NOT EXISTS idx_orders_customer_id
    ON curated.orders (customer_id);

-- Child-side foreign keys used for joins and referential checks.
CREATE INDEX IF NOT EXISTS idx_order_items_product_id
    ON curated.order_items (product_id);
CREATE INDEX IF NOT EXISTS idx_order_items_seller_id
    ON curated.order_items (seller_id);
CREATE INDEX IF NOT EXISTS idx_order_reviews_order_id
    ON curated.order_reviews (order_id);
CREATE INDEX IF NOT EXISTS idx_order_reviews_creation_date
    ON curated.order_reviews (review_creation_date);
CREATE INDEX IF NOT EXISTS idx_products_category_name
    ON curated.products (product_category_name);

-- ZIP prefix is a lookup attribute, not a unique key.
CREATE INDEX IF NOT EXISTS idx_geolocation_zip_code_prefix
    ON curated.geolocation (geolocation_zip_code_prefix);

COMMIT;
