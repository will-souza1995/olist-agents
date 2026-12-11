BEGIN;

CREATE OR REPLACE VIEW curated.active_release_context AS
SELECT r.dataset_key, r.release_id, r.raw_import_run_id,
       r.transform_run_id, r.promotion_run_id
  FROM curated.active_release a
  JOIN curated.dataset_release r
    ON r.dataset_key = a.dataset_key AND r.release_id = a.release_id
 WHERE r.dataset_key = 'olist' AND r.release_status = 'validated';

DO $views$
DECLARE
    table_name TEXT;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'olist_customers_dataset', 'olist_geolocation_dataset',
        'olist_order_items_dataset', 'olist_order_payments_dataset',
        'olist_order_reviews_dataset', 'olist_orders_dataset',
        'olist_products_dataset', 'olist_sellers_dataset',
        'product_category_name_translation'
    ] LOOP
        EXECUTE format('CREATE OR REPLACE VIEW staging.active_%I AS SELECT t.* FROM staging.%I t JOIN curated.active_release_context r ON r.dataset_key = ''olist'' AND r.transform_run_id = t.transform_run_id', table_name, table_name);
    END LOOP;
    FOREACH table_name IN ARRAY ARRAY[
        'customers', 'sellers', 'product_categories', 'products', 'orders',
        'order_items', 'order_payments', 'order_reviews', 'geolocation'
    ] LOOP
        EXECUTE format('CREATE OR REPLACE VIEW curated.active_%I AS SELECT t.* FROM curated.%I t JOIN curated.active_release_context r ON r.dataset_key = ''olist'' AND r.promotion_run_id = t.promotion_run_id', table_name, table_name);
    END LOOP;
END;
$views$;

-- A private random capability prevents callers from authorizing direct DML
-- merely by setting a predictable custom GUC. Only the SECURITY DEFINER
-- publication functions read this value and set it for their own statements.
CREATE TABLE curated.release_write_guard (
    singleton   BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    capability  UUID NOT NULL
);
INSERT INTO curated.release_write_guard(singleton, capability)
VALUES (TRUE, gen_random_uuid());
REVOKE ALL ON curated.release_write_guard FROM PUBLIC;

CREATE FUNCTION curated.release_write_authorized()
RETURNS BOOLEAN LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, curated AS $function$
    SELECT EXISTS (
        SELECT 1 FROM curated.release_write_guard g
         WHERE g.singleton
           AND g.capability::text = current_setting('olist.release_change', true)
    );
$function$;

CREATE FUNCTION curated.assert_release_complete(p_release_id BIGINT)
RETURNS VOID LANGUAGE plpgsql AS $function$
DECLARE
    release_row curated.dataset_release%ROWTYPE;
    tr staging.transform_run%ROWTYPE;
    pr curated.promotion_run%ROWTYPE;
    file_row RECORD;
    audit_row curated.promotion_table_run%ROWTYPE;
    table_count INTEGER;
    row_count BIGINT;
    ineligible_count BIGINT;
    batch_count BIGINT;
    batch_total BIGINT;
    batch_valid BIGINT;
    batch_warning BIGINT;
    batch_invalid BIGINT;
    stage_valid BIGINT;
    stage_warning BIGINT;
    stage_invalid BIGINT;
    stage_pending BIGINT;
    computed_eligible_count BIGINT;
    computed_ineligible_count BIGINT;
    invalid_valid_rows BIGINT;
    unknown_status_rows BIGINT;
    bad_ranges BIGINT;
    bad_translation_provenance_count BIGINT;
    bad_untranslated_provenance_count BIGINT;
    approved_codes TEXT[];
    curated_table_name TEXT;
    transform_totals RECORD;
BEGIN
    SELECT * INTO release_row FROM curated.dataset_release WHERE release_id = p_release_id FOR SHARE;
    IF NOT FOUND OR release_row.dataset_key <> 'olist'
       OR release_row.release_status NOT IN ('candidate', 'validated') THEN
        RAISE EXCEPTION 'release must exist in the Olist dataset and be candidate or validated';
    END IF;
    SELECT * INTO tr FROM staging.transform_run WHERE transform_run_id = release_row.transform_run_id;
    SELECT * INTO pr FROM curated.promotion_run WHERE promotion_run_id = release_row.promotion_run_id;
    IF tr.run_status <> 'succeeded' OR pr.promotion_status <> 'succeeded'
       OR pr.transform_run_id <> release_row.transform_run_id
       OR pr.raw_import_run_id <> release_row.raw_import_run_id
       OR pr.expected_table_count <> 9 OR pr.completed_table_count <> 9 THEN
        RAISE EXCEPTION 'release lineage is not a successful complete promotion';
    END IF;

    SELECT count(*) INTO table_count FROM staging.transform_file_run
     WHERE transform_run_id = release_row.transform_run_id
       AND file_status = 'succeeded' AND processed_count = expected_count;
    IF table_count <> 9 OR (SELECT count(*) FROM staging.transform_file_run
                             WHERE transform_run_id = release_row.transform_run_id) <> 9 THEN
        RAISE EXCEPTION 'release transformation does not have nine reconciled files';
    END IF;
    FOR file_row IN
        SELECT source_file_id, target_table, expected_count,
               processed_count, valid_count, warning_count, invalid_count
          FROM staging.transform_file_run
         WHERE transform_run_id = release_row.transform_run_id
    LOOP
        SELECT count(*) INTO bad_ranges
          FROM staging.transform_batch
         WHERE transform_run_id = release_row.transform_run_id
           AND source_file_id = file_row.source_file_id
           AND batch_status <> 'committed';
        IF bad_ranges <> 0 THEN
            RAISE EXCEPTION 'release has an uncommitted checkpoint for target %', file_row.target_table;
        END IF;
        EXECUTE format('SELECT count(*) FROM staging.%I WHERE transform_run_id = $1 AND source_file_id = $2',
                       file_row.target_table)
          INTO row_count USING release_row.transform_run_id, file_row.source_file_id;
        IF row_count <> file_row.expected_count THEN
            RAISE EXCEPTION 'release has unreconciled staging rows for target %', file_row.target_table;
        END IF;
        EXECUTE format($query$
            SELECT count(*) FILTER (WHERE validation_status='valid'),
                   count(*) FILTER (WHERE validation_status='warning'),
                   count(*) FILTER (WHERE validation_status='invalid'),
                   count(*) FILTER (WHERE validation_status='pending')
              FROM staging.%I WHERE transform_run_id=$1 AND source_file_id=$2
        $query$, file_row.target_table)
          INTO stage_valid, stage_warning, stage_invalid, stage_pending
          USING release_row.transform_run_id, file_row.source_file_id;
        IF stage_pending <> 0 OR stage_valid <> file_row.valid_count
           OR stage_warning <> file_row.warning_count OR stage_invalid <> file_row.invalid_count
           OR file_row.processed_count <> file_row.expected_count THEN
            RAISE EXCEPTION 'STAGING validation statuses differ from file audit for target %', file_row.target_table;
        END IF;
        SELECT count(*), COALESCE(sum(expected_count), 0)
             , COALESCE(sum(valid_count), 0), COALESCE(sum(warning_count), 0)
             , COALESCE(sum(invalid_count), 0)
          INTO batch_count, batch_total, batch_valid, batch_warning, batch_invalid
          FROM staging.transform_batch
         WHERE transform_run_id = release_row.transform_run_id
           AND source_file_id = file_row.source_file_id
           AND batch_status = 'committed'
           AND processed_count = expected_count;
        IF (file_row.expected_count > 0 AND (batch_count = 0 OR batch_total <> file_row.expected_count))
           OR batch_valid <> file_row.valid_count OR batch_warning <> file_row.warning_count
           OR batch_invalid <> file_row.invalid_count THEN
            RAISE EXCEPTION 'release has incomplete committed checkpoints for target %', file_row.target_table;
        END IF;
        SELECT count(*) INTO bad_ranges
          FROM (SELECT source_row_start, source_row_end,
                       lag(source_row_end) OVER (ORDER BY source_row_start) AS previous_end
                  FROM staging.transform_batch
                 WHERE transform_run_id = release_row.transform_run_id
                   AND source_file_id = file_row.source_file_id
                   AND batch_status = 'committed') ranges
         WHERE (previous_end IS NULL AND source_row_start <> 1)
            OR (previous_end IS NOT NULL AND source_row_start <> previous_end + 1);
        IF bad_ranges <> 0 THEN
            RAISE EXCEPTION 'release has a gap or overlap in committed checkpoints for target %', file_row.target_table;
        END IF;
        IF file_row.expected_count > 0 AND (SELECT max(source_row_end)
             FROM staging.transform_batch
            WHERE transform_run_id = release_row.transform_run_id
              AND source_file_id = file_row.source_file_id
              AND batch_status = 'committed') <> file_row.expected_count THEN
            RAISE EXCEPTION 'release checkpoint end does not match expected rows for target %', file_row.target_table;
        END IF;
    END LOOP;

    SELECT COALESCE(sum(processed_count),0) AS processed,
           COALESCE(sum(valid_count),0) AS valid,
           COALESCE(sum(warning_count),0) AS warning,
           COALESCE(sum(invalid_count),0) AS invalid,
           COALESCE(sum(expected_count),0) AS expected
      INTO transform_totals
      FROM staging.transform_file_run
     WHERE transform_run_id = release_row.transform_run_id;
    IF transform_totals.processed <> tr.processed_count
       OR transform_totals.valid <> tr.valid_count
       OR transform_totals.warning <> tr.warning_count
       OR transform_totals.invalid <> tr.invalid_count
       OR transform_totals.expected <> tr.source_record_count THEN
        RAISE EXCEPTION 'transform run totals differ from reconciled file totals';
    END IF;

    SELECT count(*) INTO table_count FROM curated.promotion_table_run
     WHERE promotion_run_id = release_row.promotion_run_id
       AND table_status = 'succeeded' AND completed_at IS NOT NULL
       AND eligible_count = promoted_count AND not_promoted_count = 0;
    IF table_count <> 9 OR (SELECT count(*) FROM curated.promotion_table_run
                             WHERE promotion_run_id = release_row.promotion_run_id) <> 9 THEN
        RAISE EXCEPTION 'promotion must have nine completed, reconciled destination audits';
    END IF;

    FOR audit_row IN
        SELECT * FROM curated.promotion_table_run
         WHERE promotion_run_id = release_row.promotion_run_id
    LOOP
        IF audit_row.target_table = 'product_category_name_translation' THEN
            SELECT count(*) INTO row_count FROM (
                SELECT product_category_name FROM staging.olist_products_dataset
                 WHERE transform_run_id = release_row.transform_run_id
                   AND product_category_name IS NOT NULL AND product_category_name <> ''
                UNION
                SELECT product_category_name FROM staging.product_category_name_translation
                 WHERE transform_run_id = release_row.transform_run_id
                   AND product_category_name IS NOT NULL AND product_category_name <> ''
            ) category_keys;
        ELSE
            EXECUTE format('SELECT count(*) FROM staging.%I WHERE transform_run_id=$1', audit_row.target_table)
              INTO row_count USING release_row.transform_run_id;
        END IF;
        IF row_count <> audit_row.source_count OR
           audit_row.eligible_count + audit_row.ineligible_count <> audit_row.source_count THEN
            RAISE EXCEPTION 'source and eligibility counts do not reconcile for target %', audit_row.target_table;
        END IF;
        approved_codes := CASE audit_row.target_table
            WHEN 'olist_orders_dataset' THEN ARRAY['invalid_temporal_sequence', 'unexpected_missing_delivered_timestamp']::TEXT[]
            WHEN 'olist_geolocation_dataset' THEN ARRAY['outside_expected_geography']::TEXT[]
            ELSE ARRAY[]::TEXT[]
        END;
        IF NOT (audit_row.allowed_warning_codes <@ approved_codes) THEN
            RAISE EXCEPTION 'promotion audit contains an unapproved warning policy for target %', audit_row.target_table;
        END IF;

        IF audit_row.target_table = 'product_category_name_translation' THEN
            SELECT count(*) INTO stage_pending
              FROM (
                  SELECT validation_status FROM staging.olist_products_dataset
                   WHERE transform_run_id = release_row.transform_run_id
                  UNION ALL
                  SELECT validation_status FROM staging.product_category_name_translation
                   WHERE transform_run_id = release_row.transform_run_id
              ) category_statuses
             WHERE validation_status = 'pending';
            SELECT count(*) INTO invalid_valid_rows
              FROM (
                  SELECT validation_status, validation_errors FROM staging.olist_products_dataset
                   WHERE transform_run_id = release_row.transform_run_id
                  UNION ALL
                  SELECT validation_status, validation_errors FROM staging.product_category_name_translation
                   WHERE transform_run_id = release_row.transform_run_id
              ) category_rows
             WHERE validation_status = 'valid' AND validation_errors <> '[]'::JSONB;
            SELECT count(*) INTO unknown_status_rows
              FROM (
                  SELECT validation_status FROM staging.olist_products_dataset
                   WHERE transform_run_id = release_row.transform_run_id
                  UNION ALL
                  SELECT validation_status FROM staging.product_category_name_translation
                   WHERE transform_run_id = release_row.transform_run_id
              ) category_statuses
             WHERE validation_status NOT IN ('valid', 'warning', 'invalid', 'pending');
            IF stage_pending <> 0 THEN
                RAISE EXCEPTION 'pending STAGING rows prevent publication for target %', audit_row.target_table;
            END IF;
            IF invalid_valid_rows <> 0 OR unknown_status_rows <> 0 THEN
                RAISE EXCEPTION 'STAGING validation status is inconsistent for target %', audit_row.target_table;
            END IF;
            SELECT count(*) INTO computed_eligible_count
              FROM (
                  SELECT product_category_name
                    FROM staging.olist_products_dataset
                   WHERE transform_run_id = release_row.transform_run_id
                     AND product_category_name IS NOT NULL AND product_category_name <> ''
                     AND validation_status = 'valid'
                  UNION
                  SELECT product_category_name
                    FROM staging.product_category_name_translation s
                   WHERE transform_run_id = release_row.transform_run_id
                     AND product_category_name IS NOT NULL AND product_category_name <> ''
                     AND (validation_status = 'valid' OR
                          (validation_status = 'warning' AND jsonb_array_length(validation_errors) > 0
                           AND NOT EXISTS (
                               SELECT 1 FROM jsonb_array_elements(s.validation_errors) e
                                WHERE e->>'severity' IS DISTINCT FROM 'warning'
                                   OR e->>'code' IS NULL
                                   OR NOT ((e->>'code') = ANY(audit_row.allowed_warning_codes))
                           )))
              ) eligible_categories;
        ELSE
            EXECUTE format($query$
                SELECT count(*) FILTER (WHERE validation_status='valid' AND validation_errors='[]'::JSONB)
                     + count(*) FILTER (WHERE validation_status='warning'
                         AND jsonb_array_length(validation_errors) > 0
                         AND NOT EXISTS (
                             SELECT 1 FROM jsonb_array_elements(validation_errors) e
                              WHERE e->>'severity' IS DISTINCT FROM 'warning'
                                 OR e->>'code' IS NULL
                              OR NOT ((e->>'code') = ANY($2))
                         )),
                       count(*) FILTER (WHERE validation_status='valid' AND validation_errors <> '[]'::JSONB),
                       count(*) FILTER (WHERE validation_status NOT IN ('valid','warning','invalid','pending'))
                  FROM staging.%I
                 WHERE transform_run_id=$1
            $query$, audit_row.target_table)
              INTO computed_eligible_count, invalid_valid_rows, unknown_status_rows
              USING release_row.transform_run_id, audit_row.allowed_warning_codes;
            EXECUTE format('SELECT count(*) FROM staging.%I WHERE transform_run_id=$1 AND validation_status=''pending''', audit_row.target_table)
              INTO stage_pending USING release_row.transform_run_id;
            IF stage_pending <> 0 THEN
                RAISE EXCEPTION 'pending STAGING rows prevent publication for target %', audit_row.target_table;
            END IF;
            IF invalid_valid_rows <> 0 OR unknown_status_rows <> 0 THEN
                RAISE EXCEPTION 'STAGING validation status is inconsistent for target %', audit_row.target_table;
            END IF;
        END IF;
        computed_ineligible_count := audit_row.source_count - computed_eligible_count;
        IF computed_ineligible_count < 0
           OR audit_row.eligible_count <> computed_eligible_count
           OR audit_row.ineligible_count <> computed_ineligible_count THEN
            RAISE EXCEPTION 'promotion eligibility counts differ from STAGING validation for target %', audit_row.target_table;
        END IF;

        curated_table_name := CASE audit_row.target_table
            WHEN 'olist_customers_dataset' THEN 'customers'
            WHEN 'olist_geolocation_dataset' THEN 'geolocation'
            WHEN 'olist_order_items_dataset' THEN 'order_items'
            WHEN 'olist_order_payments_dataset' THEN 'order_payments'
            WHEN 'olist_order_reviews_dataset' THEN 'order_reviews'
            WHEN 'olist_orders_dataset' THEN 'orders'
            WHEN 'olist_products_dataset' THEN 'products'
            WHEN 'olist_sellers_dataset' THEN 'sellers'
            WHEN 'product_category_name_translation' THEN 'product_categories'
        END;
        EXECUTE format('SELECT count(*) FROM curated.%I WHERE promotion_run_id = $1', curated_table_name)
          INTO row_count USING release_row.promotion_run_id;
        IF row_count <> audit_row.promoted_count THEN
            RAISE EXCEPTION 'promotion count differs from CURATED rows for target %', audit_row.target_table;
        END IF;

        IF audit_row.target_table = 'product_category_name_translation' THEN
            EXECUTE $query$
                SELECT count(*) FROM curated.product_categories c
                JOIN staging.product_category_name_translation s
                  ON s.transform_run_id = c.transform_run_id
                 AND s.source_file_id = c.translation_source_file_id
                 AND s.source_row_number = c.translation_source_row_number
                WHERE c.promotion_run_id = $1
                  AND c.translation_source_file_id IS NOT NULL
                  AND (s.validation_status NOT IN ('valid','warning') OR
                       (s.validation_status = 'valid' AND jsonb_array_length(s.validation_errors) <> 0) OR
                       (s.validation_status = 'warning' AND
                           (jsonb_array_length(s.validation_errors) = 0 OR EXISTS (
                               SELECT 1 FROM jsonb_array_elements(s.validation_errors) e
                                WHERE e->>'severity' IS DISTINCT FROM 'warning'
                                   OR e->>'code' IS NULL
                                   OR NOT ((e->>'code') = ANY($2))))))
            $query$ INTO bad_translation_provenance_count
              USING release_row.promotion_run_id, audit_row.allowed_warning_codes;
            EXECUTE $query$
                SELECT count(*) FROM curated.product_categories c
                 WHERE c.promotion_run_id = $1
                   AND c.translation_source_file_id IS NULL
                   AND NOT EXISTS (
                       SELECT 1 FROM staging.olist_products_dataset s
                        WHERE s.transform_run_id = c.transform_run_id
                          AND s.product_category_name = c.product_category_name
                          AND s.validation_status = 'valid'
                          AND jsonb_array_length(s.validation_errors) = 0
                   )
            $query$ INTO bad_untranslated_provenance_count
              USING release_row.promotion_run_id;
            IF bad_translation_provenance_count <> 0 THEN
                RAISE EXCEPTION 'translated category has invalid or policy-disallowed STAGING provenance';
            END IF;
            IF bad_untranslated_provenance_count <> 0 THEN
                RAISE EXCEPTION 'untranslated category lacks eligible product provenance';
            END IF;
        ELSE
            EXECUTE format($query$
                SELECT count(*) FROM curated.%I c
                JOIN staging.%I s
                  ON s.transform_run_id = c.transform_run_id
                 AND s.source_file_id = c.source_file_id
                 AND s.source_row_number = c.source_row_number
                WHERE c.promotion_run_id = $1
                  AND (s.validation_status NOT IN ('valid','warning') OR
                       (s.validation_status = 'valid' AND jsonb_array_length(s.validation_errors) <> 0) OR
                       (s.validation_status = 'warning' AND EXISTS (
                           SELECT 1 FROM jsonb_array_elements(s.validation_errors) e
                            WHERE e->>'severity' IS DISTINCT FROM 'warning'
                               OR NOT ((e->>'code') = ANY($2)))))
            $query$, curated_table_name, audit_row.target_table)
              INTO ineligible_count USING release_row.promotion_run_id, audit_row.allowed_warning_codes;
            IF ineligible_count <> 0 THEN
                RAISE EXCEPTION 'promotion contains pending, invalid, or policy-disallowed rows for target %', audit_row.target_table;
            END IF;
        END IF;
    END LOOP;
END;
$function$;

CREATE FUNCTION curated.validate_release(p_release_id BIGINT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, curated, staging, raw AS $function$
DECLARE
    release_row curated.dataset_release%ROWTYPE;
    prior_setting TEXT;
    capability_token TEXT;
BEGIN
    SELECT * INTO release_row FROM curated.dataset_release WHERE release_id = p_release_id FOR UPDATE;
    IF NOT FOUND OR release_row.release_status <> 'candidate' THEN
        RAISE EXCEPTION 'only an existing candidate release can be validated';
    END IF;
    PERFORM curated.assert_release_complete(p_release_id);
    prior_setting := current_setting('olist.release_change', true);
    SELECT capability::text INTO STRICT capability_token FROM curated.release_write_guard WHERE singleton;
    PERFORM set_config('olist.release_change', capability_token, true);
    UPDATE curated.dataset_release SET release_status = 'validated', validated_at = CURRENT_TIMESTAMP
     WHERE release_id = p_release_id;
    PERFORM set_config('olist.release_change', COALESCE(prior_setting, ''), true);
END;
$function$;

CREATE FUNCTION curated.activate_release(
    p_dataset_key TEXT, p_release_id BIGINT, p_approval_reference TEXT
) RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, curated, staging, raw AS $function$
DECLARE
    prior_release BIGINT;
    target curated.dataset_release%ROWTYPE;
    prior_setting TEXT;
    capability_token TEXT;
BEGIN
    IF p_dataset_key IS DISTINCT FROM 'olist' OR p_approval_reference IS NULL
       OR length(btrim(p_approval_reference)) = 0 THEN
        RAISE EXCEPTION 'Olist dataset key and explicit approval reference are required';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(p_dataset_key, 0));
    SELECT * INTO target FROM curated.dataset_release WHERE dataset_key = p_dataset_key
      AND release_id = p_release_id FOR SHARE;
    IF NOT FOUND OR target.release_status <> 'validated' THEN
        RAISE EXCEPTION 'release must be validated before activation';
    END IF;
    PERFORM curated.assert_release_complete(p_release_id);
    SELECT release_id INTO prior_release FROM curated.active_release
     WHERE dataset_key = p_dataset_key FOR UPDATE;
    IF prior_release = p_release_id THEN
        RAISE EXCEPTION 'release is already active';
    END IF;
    prior_setting := current_setting('olist.release_change', true);
    SELECT capability::text INTO STRICT capability_token FROM curated.release_write_guard WHERE singleton;
    PERFORM set_config('olist.release_change', capability_token, true);
    INSERT INTO curated.release_event
        (dataset_key, release_id, previous_release_id, event_type, approval_reference)
    VALUES (p_dataset_key, p_release_id, prior_release, 'activation', p_approval_reference);
    INSERT INTO curated.active_release (dataset_key, release_id)
    VALUES (p_dataset_key, p_release_id)
    ON CONFLICT (dataset_key) DO UPDATE
       SET release_id = EXCLUDED.release_id, activated_at = CURRENT_TIMESTAMP;
    PERFORM set_config('olist.release_change', COALESCE(prior_setting, ''), true);
END;
$function$;

CREATE FUNCTION curated.rollback_release(
    p_dataset_key TEXT, p_approval_reference TEXT
) RETURNS BIGINT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, curated, staging, raw AS $function$
DECLARE
    current_release BIGINT;
    target_release BIGINT;
    prior_setting TEXT;
    capability_token TEXT;
BEGIN
    IF p_dataset_key IS DISTINCT FROM 'olist' OR p_approval_reference IS NULL
       OR length(btrim(p_approval_reference)) = 0 THEN
        RAISE EXCEPTION 'Olist dataset key and explicit approval reference are required';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(p_dataset_key, 0));
    SELECT release_id INTO current_release FROM curated.active_release
     WHERE dataset_key = p_dataset_key FOR UPDATE;
    IF current_release IS NULL THEN RAISE EXCEPTION 'dataset has no active release'; END IF;
    SELECT previous_release_id INTO target_release FROM curated.release_event
     WHERE dataset_key = p_dataset_key AND release_id = current_release
       AND event_type = 'activation' AND previous_release_id IS NOT NULL
       AND release_event_id = (SELECT max(e2.release_event_id) FROM curated.release_event e2
                                WHERE e2.dataset_key = p_dataset_key
                                  AND e2.event_type = 'activation'
                                  AND e2.release_id = current_release)
     ORDER BY release_event_id DESC LIMIT 1;
    IF target_release IS NULL THEN RAISE EXCEPTION 'no earlier activated release is available for rollback'; END IF;
    PERFORM curated.assert_release_complete(target_release);
    IF NOT EXISTS (SELECT 1 FROM curated.dataset_release
                    WHERE release_id = target_release AND release_status = 'validated') THEN
        RAISE EXCEPTION 'previous release is no longer validated';
    END IF;
    prior_setting := current_setting('olist.release_change', true);
    SELECT capability::text INTO STRICT capability_token FROM curated.release_write_guard WHERE singleton;
    PERFORM set_config('olist.release_change', capability_token, true);
    INSERT INTO curated.release_event
        (dataset_key, release_id, previous_release_id, event_type, approval_reference)
    VALUES (p_dataset_key, target_release, current_release, 'rollback', p_approval_reference);
    UPDATE curated.active_release SET release_id = target_release, activated_at = CURRENT_TIMESTAMP
     WHERE dataset_key = p_dataset_key;
    PERFORM set_config('olist.release_change', COALESCE(prior_setting, ''), true);
    RETURN target_release;
END;
$function$;

-- In-flight RAW→STAGING work remains writable. Committed checkpoints and
-- successful runs are immutable; new retries use only uncommitted ranges.
CREATE FUNCTION staging.guard_transform_run_mutation()
RETURNS trigger LANGUAGE plpgsql AS $function$
DECLARE run_id BIGINT;
BEGIN
    IF TG_OP = 'TRUNCATE' THEN RAISE EXCEPTION 'transform audit is retained; TRUNCATE is forbidden'; END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.run_status = 'succeeded' THEN RAISE EXCEPTION 'transform runs must be completed through the runner'; END IF;
        RETURN NEW;
    END IF;
    run_id := OLD.transform_run_id;
    IF TG_OP = 'DELETE' OR OLD.run_status = 'succeeded' OR
       EXISTS (SELECT 1 FROM curated.dataset_release WHERE transform_run_id = run_id) OR
       EXISTS (SELECT 1 FROM curated.active_release a JOIN curated.dataset_release r USING (dataset_key, release_id)
                WHERE r.transform_run_id = run_id) THEN
        RAISE EXCEPTION 'completed or referenced transform runs are immutable';
    END IF;
    RETURN NEW;
END;
$function$;
CREATE TRIGGER trg_transform_run_immutable
    BEFORE INSERT OR UPDATE OR DELETE ON staging.transform_run
    FOR EACH ROW EXECUTE FUNCTION staging.guard_transform_run_mutation();
CREATE TRIGGER trg_transform_run_no_truncate
    BEFORE TRUNCATE ON staging.transform_run FOR EACH STATEMENT
    EXECUTE FUNCTION staging.guard_transform_run_mutation();

CREATE FUNCTION staging.guard_transform_file_mutation()
RETURNS trigger LANGUAGE plpgsql AS $function$
DECLARE run_id BIGINT; status_value TEXT;
BEGIN
    IF TG_OP = 'TRUNCATE' THEN RAISE EXCEPTION 'transform audit is retained; TRUNCATE is forbidden'; END IF;
    run_id := CASE WHEN TG_OP = 'INSERT' THEN NEW.transform_run_id ELSE OLD.transform_run_id END;
    SELECT run_status INTO status_value FROM staging.transform_run WHERE transform_run_id = run_id;
    IF status_value = 'succeeded' OR EXISTS (
        SELECT 1 FROM curated.dataset_release d WHERE d.transform_run_id = run_id
    ) THEN RAISE EXCEPTION 'files of a completed or referenced transform are immutable'; END IF;
    IF TG_OP = 'INSERT' THEN RETURN NEW; END IF;
    IF TG_OP = 'DELETE' OR OLD.file_status = 'succeeded' THEN
        RAISE EXCEPTION 'successful transform file audit rows are immutable';
    END IF;
    RETURN NEW;
END;
$function$;
CREATE TRIGGER trg_transform_file_run_immutable
    BEFORE INSERT OR UPDATE OR DELETE ON staging.transform_file_run
    FOR EACH ROW EXECUTE FUNCTION staging.guard_transform_file_mutation();
CREATE TRIGGER trg_transform_file_run_no_truncate
    BEFORE TRUNCATE ON staging.transform_file_run FOR EACH STATEMENT
    EXECUTE FUNCTION staging.guard_transform_file_mutation();

CREATE FUNCTION staging.guard_transform_batch_mutation()
RETURNS trigger LANGUAGE plpgsql AS $function$
DECLARE run_id BIGINT;
BEGIN
    IF TG_OP = 'TRUNCATE' THEN RAISE EXCEPTION 'transform audit is retained; TRUNCATE is forbidden'; END IF;
    run_id := CASE WHEN TG_OP = 'INSERT' THEN NEW.transform_run_id ELSE OLD.transform_run_id END;
    IF EXISTS (SELECT 1 FROM staging.transform_run WHERE transform_run_id = run_id AND run_status = 'succeeded')
       OR EXISTS (SELECT 1 FROM curated.dataset_release WHERE transform_run_id = run_id) THEN
        RAISE EXCEPTION 'batches of a completed or referenced transform are immutable';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.batch_status = 'committed' THEN RAISE EXCEPTION 'insert a running batch before committing it'; END IF;
        RETURN NEW;
    END IF;
    IF TG_OP = 'DELETE' OR OLD.batch_status = 'committed' THEN
        RAISE EXCEPTION 'committed transform batches are immutable';
    END IF;
    RETURN NEW;
END;
$function$;
CREATE TRIGGER trg_transform_batch_immutable
    BEFORE INSERT OR UPDATE OR DELETE ON staging.transform_batch
    FOR EACH ROW EXECUTE FUNCTION staging.guard_transform_batch_mutation();
CREATE TRIGGER trg_transform_batch_no_truncate
    BEFORE TRUNCATE ON staging.transform_batch FOR EACH STATEMENT
    EXECUTE FUNCTION staging.guard_transform_batch_mutation();

CREATE FUNCTION staging.guard_staging_row_mutation()
RETURNS trigger LANGUAGE plpgsql AS $function$
DECLARE run_id BIGINT; file_id BIGINT; row_no BIGINT;
BEGIN
    IF TG_OP = 'TRUNCATE' THEN RAISE EXCEPTION 'versioned STAGING rows cannot be truncated'; END IF;
    IF TG_OP = 'INSERT' THEN
        run_id := NEW.transform_run_id; file_id := NEW.source_file_id; row_no := NEW.source_row_number;
    ELSE
        run_id := OLD.transform_run_id; file_id := OLD.source_file_id; row_no := OLD.source_row_number;
    END IF;
    IF EXISTS (SELECT 1 FROM staging.transform_run WHERE transform_run_id = run_id AND run_status = 'succeeded')
       OR EXISTS (SELECT 1 FROM curated.dataset_release WHERE transform_run_id = run_id)
       OR EXISTS (SELECT 1 FROM curated.active_release a JOIN curated.dataset_release r USING (dataset_key, release_id)
                   WHERE r.transform_run_id = run_id)
       OR EXISTS (SELECT 1 FROM staging.transform_batch b
                   WHERE b.transform_run_id = run_id AND b.source_file_id = file_id
                     AND b.batch_status = 'committed' AND row_no BETWEEN b.source_row_start AND b.source_row_end) THEN
        RAISE EXCEPTION 'STAGING row belongs to a completed, committed, or released version';
    END IF;
    IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'STAGING rows are retained; retry only uncommitted work'; END IF;
    RETURN NEW;
END;
$function$;

CREATE FUNCTION staging.reject_versioned_truncate()
RETURNS trigger LANGUAGE plpgsql AS $function$
BEGIN RAISE EXCEPTION 'TRUNCATE is forbidden on versioned STAGING'; END;
$function$;
DO $staging_guards$
DECLARE table_name TEXT;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'olist_customers_dataset', 'olist_geolocation_dataset',
        'olist_order_items_dataset', 'olist_order_payments_dataset',
        'olist_order_reviews_dataset', 'olist_orders_dataset',
        'olist_products_dataset', 'olist_sellers_dataset',
        'product_category_name_translation'
    ] LOOP
        EXECUTE format('CREATE TRIGGER trg_%I_version_guard BEFORE INSERT OR UPDATE OR DELETE ON staging.%I FOR EACH ROW EXECUTE FUNCTION staging.guard_staging_row_mutation()', table_name, table_name);
        EXECUTE format('CREATE TRIGGER trg_%I_no_truncate BEFORE TRUNCATE ON staging.%I FOR EACH STATEMENT EXECUTE FUNCTION staging.reject_versioned_truncate()', table_name, table_name);
    END LOOP;
END;
$staging_guards$;

CREATE FUNCTION curated.guard_promotion_run_mutation()
RETURNS trigger LANGUAGE plpgsql AS $function$
BEGIN
    IF TG_OP = 'TRUNCATE' THEN RAISE EXCEPTION 'promotion audit is retained; TRUNCATE is forbidden'; END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.promotion_status = 'succeeded' THEN RAISE EXCEPTION 'promotion must be built before it can succeed'; END IF;
        RETURN NEW;
    END IF;
    IF TG_OP = 'DELETE' OR OLD.promotion_status = 'succeeded' OR
       EXISTS (SELECT 1 FROM curated.active_release a JOIN curated.dataset_release r USING (dataset_key, release_id)
                WHERE r.promotion_run_id = OLD.promotion_run_id) THEN
        RAISE EXCEPTION 'successful or published promotions are immutable';
    END IF;
    RETURN NEW;
END;
$function$;
CREATE TRIGGER trg_promotion_run_immutable
    BEFORE INSERT OR UPDATE OR DELETE ON curated.promotion_run
    FOR EACH ROW EXECUTE FUNCTION curated.guard_promotion_run_mutation();
CREATE TRIGGER trg_promotion_run_no_truncate
    BEFORE TRUNCATE ON curated.promotion_run FOR EACH STATEMENT
    EXECUTE FUNCTION curated.guard_promotion_run_mutation();

CREATE FUNCTION curated.guard_promotion_table_run_mutation()
RETURNS trigger LANGUAGE plpgsql AS $function$
DECLARE run_id BIGINT; status_value TEXT;
BEGIN
    IF TG_OP = 'TRUNCATE' THEN RAISE EXCEPTION 'promotion audit is retained; TRUNCATE is forbidden'; END IF;
    run_id := CASE WHEN TG_OP = 'INSERT' THEN NEW.promotion_run_id ELSE OLD.promotion_run_id END;
    SELECT promotion_status INTO status_value FROM curated.promotion_run WHERE promotion_run_id = run_id;
    IF status_value = 'succeeded' OR EXISTS (
        SELECT 1 FROM curated.active_release a JOIN curated.dataset_release r USING (dataset_key, release_id)
         WHERE r.promotion_run_id = run_id
    ) THEN RAISE EXCEPTION 'audit of a successful or published promotion is immutable'; END IF;
    IF TG_OP = 'INSERT' THEN RETURN NEW; END IF;
    IF TG_OP = 'DELETE' OR OLD.table_status = 'succeeded' THEN
        RAISE EXCEPTION 'completed destination audit rows are immutable';
    END IF;
    RETURN NEW;
END;
$function$;
CREATE TRIGGER trg_promotion_table_run_immutable
    BEFORE INSERT OR UPDATE OR DELETE ON curated.promotion_table_run
    FOR EACH ROW EXECUTE FUNCTION curated.guard_promotion_table_run_mutation();
CREATE TRIGGER trg_promotion_table_run_no_truncate
    BEFORE TRUNCATE ON curated.promotion_table_run FOR EACH STATEMENT
    EXECUTE FUNCTION curated.guard_promotion_table_run_mutation();

CREATE FUNCTION curated.guard_curated_row_mutation()
RETURNS trigger LANGUAGE plpgsql AS $function$
DECLARE
    promo_id BIGINT;
    transform_id BIGINT;
    file_id BIGINT;
    row_no BIGINT;
    staging_table_name TEXT;
    status_value TEXT;
    errors_value JSONB;
    warning_codes TEXT[];
    approved_codes TEXT[];
BEGIN
    IF TG_OP = 'TRUNCATE' THEN RAISE EXCEPTION 'versioned CURATED rows cannot be truncated'; END IF;
    promo_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.promotion_run_id ELSE NEW.promotion_run_id END;
    SELECT promotion_status INTO status_value FROM curated.promotion_run WHERE promotion_run_id = promo_id;
    IF status_value = 'succeeded' OR EXISTS (
        SELECT 1 FROM curated.active_release a JOIN curated.dataset_release r USING (dataset_key, release_id)
         WHERE r.promotion_run_id = promo_id
    ) THEN RAISE EXCEPTION 'CURATED rows of a completed or published promotion are immutable'; END IF;
    IF TG_OP <> 'DELETE' THEN
        promo_id := NEW.promotion_run_id;
        transform_id := NEW.transform_run_id;
        CASE TG_TABLE_NAME
            WHEN 'customers' THEN staging_table_name := 'olist_customers_dataset';
            WHEN 'sellers' THEN staging_table_name := 'olist_sellers_dataset';
            WHEN 'product_categories' THEN staging_table_name := 'product_category_name_translation';
            WHEN 'products' THEN staging_table_name := 'olist_products_dataset';
            WHEN 'orders' THEN staging_table_name := 'olist_orders_dataset';
            WHEN 'order_items' THEN staging_table_name := 'olist_order_items_dataset';
            WHEN 'order_payments' THEN staging_table_name := 'olist_order_payments_dataset';
            WHEN 'order_reviews' THEN staging_table_name := 'olist_order_reviews_dataset';
            WHEN 'geolocation' THEN staging_table_name := 'olist_geolocation_dataset';
        END CASE;
        IF TG_TABLE_NAME = 'product_categories' THEN
            file_id := NEW.translation_source_file_id;
            row_no := NEW.translation_source_row_number;
        ELSE
            file_id := NEW.source_file_id;
            row_no := NEW.source_row_number;
        END IF;
        -- Product-derived categories may intentionally have no translation row.
        IF file_id IS NOT NULL THEN
            SELECT p.allowed_warning_codes INTO warning_codes
              FROM curated.promotion_table_run p
             WHERE p.promotion_run_id = promo_id AND p.target_table = staging_table_name
               AND p.table_status IN ('running', 'partial', 'failed');
            IF NOT FOUND THEN
                RAISE EXCEPTION 'destination audit must be running before CURATED rows are written';
            END IF;
            EXECUTE format('SELECT validation_status, validation_errors FROM staging.%I WHERE transform_run_id=$1 AND source_file_id=$2 AND source_row_number=$3', staging_table_name)
              INTO status_value, errors_value USING transform_id, file_id, row_no;
            IF NOT FOUND THEN RAISE EXCEPTION 'CURATED row has no matching STAGING provenance'; END IF;
            approved_codes := CASE staging_table_name
                WHEN 'olist_orders_dataset' THEN ARRAY['invalid_temporal_sequence', 'unexpected_missing_delivered_timestamp']::TEXT[]
                WHEN 'olist_geolocation_dataset' THEN ARRAY['outside_expected_geography']::TEXT[]
                ELSE ARRAY[]::TEXT[]
            END;
            IF status_value = 'valid' THEN
                IF jsonb_array_length(errors_value) <> 0 THEN
                    RAISE EXCEPTION 'valid STAGING row contains validation issues';
                END IF;
            ELSIF status_value = 'warning' THEN
                IF NOT (warning_codes <@ approved_codes) OR jsonb_array_length(errors_value) = 0 OR EXISTS (
                    SELECT 1 FROM jsonb_array_elements(errors_value) e
                     WHERE e->>'severity' IS DISTINCT FROM 'warning'
                        OR NOT ((e->>'code') = ANY(warning_codes))
                ) THEN
                    RAISE EXCEPTION 'STAGING warning is not allowed by the destination policy';
                END IF;
            ELSE
                RAISE EXCEPTION 'pending or invalid STAGING rows cannot be promoted';
            END IF;
        ELSIF TG_TABLE_NAME = 'product_categories' AND NOT EXISTS (
            SELECT 1 FROM staging.olist_products_dataset s
             WHERE s.transform_run_id = transform_id
               AND s.product_category_name = NEW.product_category_name
               AND s.validation_status = 'valid'
               AND jsonb_array_length(s.validation_errors) = 0
        ) THEN
            RAISE EXCEPTION 'untranslated category must originate from an eligible STAGING product';
        END IF;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        SELECT promotion_status INTO status_value FROM curated.promotion_run WHERE promotion_run_id = OLD.promotion_run_id;
        IF status_value = 'succeeded' OR EXISTS (
            SELECT 1 FROM curated.active_release a JOIN curated.dataset_release r USING (dataset_key, release_id)
             WHERE r.promotion_run_id = OLD.promotion_run_id
        ) THEN RAISE EXCEPTION 'CURATED rows of a completed or published promotion are immutable'; END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'CURATED versions are retained; build a replacement promotion'; END IF;
    RETURN NEW;
END;
$function$;
CREATE FUNCTION curated.reject_versioned_truncate()
RETURNS trigger LANGUAGE plpgsql AS $function$
BEGIN RAISE EXCEPTION 'TRUNCATE is forbidden on versioned CURATED'; END;
$function$;
DO $curated_guards$
DECLARE table_name TEXT;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'customers', 'sellers', 'product_categories', 'products', 'orders',
        'order_items', 'order_payments', 'order_reviews', 'geolocation'
    ] LOOP
        EXECUTE format('CREATE TRIGGER trg_%I_version_guard BEFORE INSERT OR UPDATE OR DELETE ON curated.%I FOR EACH ROW EXECUTE FUNCTION curated.guard_curated_row_mutation()', table_name, table_name);
        EXECUTE format('CREATE TRIGGER trg_%I_no_truncate BEFORE TRUNCATE ON curated.%I FOR EACH STATEMENT EXECUTE FUNCTION curated.reject_versioned_truncate()', table_name, table_name);
    END LOOP;
END;
$curated_guards$;

CREATE FUNCTION curated.guard_active_release_mutation()
RETURNS trigger LANGUAGE plpgsql AS $function$
BEGIN
    IF NOT curated.release_write_authorized() THEN
        RAISE EXCEPTION 'active_release changes are allowed only through validate/activate/rollback functions';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$function$;
CREATE TRIGGER trg_active_release_guard
    BEFORE INSERT OR UPDATE OR DELETE ON curated.active_release
    FOR EACH ROW EXECUTE FUNCTION curated.guard_active_release_mutation();
CREATE FUNCTION curated.reject_active_release_truncate()
RETURNS trigger LANGUAGE plpgsql AS $function$
BEGIN RAISE EXCEPTION 'active_release cannot be truncated'; END;
$function$;
CREATE TRIGGER trg_active_release_no_truncate
    BEFORE TRUNCATE ON curated.active_release FOR EACH STATEMENT
    EXECUTE FUNCTION curated.reject_active_release_truncate();

CREATE FUNCTION curated.guard_release_event_insert()
RETURNS trigger LANGUAGE plpgsql AS $function$
BEGIN
    IF NOT curated.release_write_authorized() THEN
        RAISE EXCEPTION 'release events can be appended only through publication functions';
    END IF;
    RETURN NEW;
END;
$function$;
CREATE TRIGGER trg_release_event_insert_guard
    BEFORE INSERT ON curated.release_event
    FOR EACH ROW EXECUTE FUNCTION curated.guard_release_event_insert();

REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON curated.active_release FROM PUBLIC;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON curated.release_event FROM PUBLIC;
REVOKE UPDATE, DELETE, TRUNCATE ON curated.dataset_release FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION curated.validate_release(BIGINT),
    curated.activate_release(TEXT, BIGINT, TEXT), curated.rollback_release(TEXT, TEXT)
    FROM PUBLIC;

COMMENT ON VIEW curated.active_release_context IS
    'Único contexto publicado do dataset Olist; STAGING e CURATED compartilham o mesmo release.';
COMMENT ON FUNCTION curated.assert_release_complete(BIGINT) IS
    'Reconcilia arquivos/checkpoints STAGING, auditorias por destino e linhas CURATED elegíveis.';
COMMENT ON FUNCTION curated.rollback_release(TEXT, TEXT) IS
    'Desfaz uma ativação por vez, percorrendo a cadeia de ativações sem alternar para frente.';
COMMIT;
