BEGIN;

CREATE TABLE curated.promotion_run (
    promotion_run_id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    transform_run_id          BIGINT NOT NULL,
    raw_import_run_id         BIGINT NOT NULL,
    curated_model_fingerprint TEXT NOT NULL
                                  CHECK (length(btrim(curated_model_fingerprint)) > 0),
    promotion_status          TEXT NOT NULL DEFAULT 'pending'
                                  CHECK (promotion_status IN
                                      ('pending', 'running', 'succeeded', 'partial', 'failed')),
    expected_table_count      SMALLINT NOT NULL DEFAULT 9
                                  CHECK (expected_table_count = 9),
    completed_table_count     SMALLINT NOT NULL DEFAULT 0
                                  CHECK (completed_table_count BETWEEN 0 AND 9),
    started_at                TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at               TIMESTAMPTZ,
    error_code                TEXT
                                  CHECK (error_code IS NULL OR
                                      error_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    CONSTRAINT uq_promotion_run_model_version
        UNIQUE (transform_run_id, curated_model_fingerprint),
    CONSTRAINT uq_promotion_run_release_identity
        UNIQUE (promotion_run_id, transform_run_id, raw_import_run_id),
    CONSTRAINT fk_promotion_run_transform
        FOREIGN KEY (transform_run_id, raw_import_run_id)
        REFERENCES staging.transform_run (transform_run_id, raw_import_run_id)
        ON DELETE RESTRICT,
    CHECK (finished_at IS NULL OR finished_at >= started_at),
    CHECK (promotion_status <> 'succeeded' OR
           (finished_at IS NOT NULL AND completed_table_count = expected_table_count))
);

CREATE INDEX idx_promotion_run_status_started
    ON curated.promotion_run (promotion_status, started_at);

CREATE TABLE curated.promotion_table_run (
    promotion_run_id            BIGINT NOT NULL
                                    REFERENCES curated.promotion_run (promotion_run_id) ON DELETE RESTRICT,
    target_table                TEXT NOT NULL CHECK (target_table IN (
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
    eligible_count              BIGINT NOT NULL DEFAULT 0 CHECK (eligible_count >= 0),
    promoted_count              BIGINT NOT NULL DEFAULT 0 CHECK (promoted_count >= 0),
    not_promoted_count          BIGINT NOT NULL DEFAULT 0 CHECK (not_promoted_count >= 0),
    source_count                BIGINT NOT NULL DEFAULT 0 CHECK (source_count >= 0),
    ineligible_count             BIGINT NOT NULL DEFAULT 0 CHECK (ineligible_count >= 0),
    allowed_warning_codes       TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    table_status                TEXT NOT NULL DEFAULT 'pending'
                                    CHECK (table_status IN ('pending', 'running', 'succeeded', 'partial', 'failed')),
    started_at                  TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at                TIMESTAMPTZ,
    error_code                  TEXT CHECK (error_code IS NULL OR
                                    error_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    PRIMARY KEY (promotion_run_id, target_table),
    CHECK (source_count = eligible_count + ineligible_count),
    CHECK (eligible_count = promoted_count + not_promoted_count),
    CHECK (completed_at IS NULL OR completed_at >= started_at),
    CHECK (table_status <> 'succeeded' OR
           (completed_at IS NOT NULL AND promoted_count = eligible_count AND not_promoted_count = 0))
);

CREATE INDEX idx_promotion_table_run_status
    ON curated.promotion_table_run (promotion_run_id, table_status);

CREATE TABLE curated.dataset_release (
    release_id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dataset_key        TEXT NOT NULL CHECK (dataset_key = 'olist'),
    raw_import_run_id  BIGINT NOT NULL,
    transform_run_id   BIGINT NOT NULL,
    promotion_run_id   BIGINT NOT NULL,
    release_status     TEXT NOT NULL DEFAULT 'candidate'
                           CHECK (release_status IN ('candidate', 'validated', 'rejected')),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    validated_at       TIMESTAMPTZ,
    CONSTRAINT uq_dataset_release_key_identity
        UNIQUE (dataset_key, release_id),
    CONSTRAINT uq_dataset_release_versions
        UNIQUE (dataset_key, raw_import_run_id, transform_run_id, promotion_run_id),
    CONSTRAINT fk_dataset_release_transform
        FOREIGN KEY (transform_run_id, raw_import_run_id)
        REFERENCES staging.transform_run (transform_run_id, raw_import_run_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_dataset_release_promotion
        FOREIGN KEY (promotion_run_id, transform_run_id, raw_import_run_id)
        REFERENCES curated.promotion_run
                   (promotion_run_id, transform_run_id, raw_import_run_id)
        ON DELETE RESTRICT,
    CHECK (release_status <> 'validated' OR validated_at IS NOT NULL)
);

CREATE INDEX idx_dataset_release_status
    ON curated.dataset_release (dataset_key, release_status, created_at);

CREATE TABLE curated.active_release (
    dataset_key  TEXT PRIMARY KEY CHECK (dataset_key = 'olist'),
    release_id   BIGINT NOT NULL UNIQUE,
    activated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_active_release_dataset_release
        FOREIGN KEY (dataset_key, release_id)
        REFERENCES curated.dataset_release (dataset_key, release_id)
        ON DELETE RESTRICT
);

CREATE TABLE curated.release_event (
    release_event_id    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dataset_key         TEXT NOT NULL CHECK (dataset_key = 'olist'),
    release_id          BIGINT NOT NULL,
    previous_release_id BIGINT,
    event_type          TEXT NOT NULL CHECK (event_type IN ('activation', 'rollback')),
    event_at            TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    approval_reference  TEXT NOT NULL
                            CHECK (length(btrim(approval_reference)) > 0),
    CONSTRAINT fk_release_event_release
        FOREIGN KEY (dataset_key, release_id)
        REFERENCES curated.dataset_release (dataset_key, release_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_release_event_previous_release
        FOREIGN KEY (dataset_key, previous_release_id)
        REFERENCES curated.dataset_release (dataset_key, release_id)
        ON DELETE RESTRICT,
    CHECK (event_type <> 'rollback' OR previous_release_id IS NOT NULL)
);

CREATE INDEX idx_release_event_history
    ON curated.release_event (dataset_key, release_event_id DESC);

CREATE FUNCTION curated.guard_dataset_release_immutability()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.release_status <> 'candidate' OR NEW.validated_at IS NOT NULL THEN
            RAISE EXCEPTION 'new dataset releases must start as candidates';
        END IF;
        RETURN NEW;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'curated.dataset_release rows are retained';
    END IF;
    IF (NEW.dataset_key, NEW.raw_import_run_id, NEW.transform_run_id,
        NEW.promotion_run_id, NEW.created_at)
       IS DISTINCT FROM
       (OLD.dataset_key, OLD.raw_import_run_id, OLD.transform_run_id,
        OLD.promotion_run_id, OLD.created_at) THEN
        RAISE EXCEPTION 'curated.dataset_release identity is immutable';
    END IF;
    IF OLD.release_status <> 'candidate' OR
       NEW.release_status NOT IN ('validated', 'rejected') OR
       NOT curated.release_write_authorized() THEN
        RAISE EXCEPTION 'dataset release status is final after candidate validation';
    END IF;
    RETURN NEW;
END;
$function$;

CREATE TRIGGER trg_dataset_release_immutable
    BEFORE INSERT OR UPDATE OR DELETE ON curated.dataset_release
    FOR EACH ROW EXECUTE FUNCTION curated.guard_dataset_release_immutability();

CREATE FUNCTION curated.reject_release_event_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    RAISE EXCEPTION 'curated.release_event is append-only';
END;
$function$;

CREATE TRIGGER trg_dataset_release_no_truncate
    BEFORE TRUNCATE ON curated.dataset_release
    FOR EACH STATEMENT EXECUTE FUNCTION curated.reject_release_event_mutation();

CREATE TRIGGER trg_release_event_append_only
    BEFORE UPDATE OR DELETE ON curated.release_event
    FOR EACH ROW EXECUTE FUNCTION curated.reject_release_event_mutation();

CREATE TRIGGER trg_release_event_no_truncate
    BEFORE TRUNCATE ON curated.release_event
    FOR EACH STATEMENT EXECUTE FUNCTION curated.reject_release_event_mutation();

COMMENT ON TABLE curated.promotion_run IS
    'Versao auditavel da promocao CURATED, vinculada a um run STAGING e fingerprint do modelo.';
COMMENT ON TABLE curated.dataset_release IS
    'Candidato imutavel que vincula importacao RAW, transformacao STAGING e promocao CURATED.';
COMMENT ON TABLE curated.active_release IS
    'Ponteiro unico para o release publicado por conjunto logico; migrations nao o preenchem.';
COMMENT ON TABLE curated.release_event IS
    'Historico append-only de ativacoes e rollbacks de releases.';
COMMENT ON FUNCTION curated.guard_dataset_release_immutability() IS
    'Permite somente a decisão final candidate→validated/rejected; preserva identidade e histórico.';

COMMIT;

