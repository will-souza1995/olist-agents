-- Bootstrap gerenciado por src.migration_ledger.MigrationLedger.
-- Deve ser aplicado e registrado na mesma transação pelo runner; não executar
-- manualmente fora desse fluxo.
CREATE SCHEMA migration_control;

CREATE TABLE migration_control.migration_attempt (
    attempt_id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    migration_id        TEXT NOT NULL
                            CONSTRAINT ck_migration_attempt_id
                            CHECK (migration_id ~ '^[0-9]{3}_[a-z0-9_]+$'),
    file_name           TEXT NOT NULL,
    checksum_sha256     CHAR(64) NOT NULL
                            CONSTRAINT ck_migration_attempt_checksum
                            CHECK (checksum_sha256 ~ '^[0-9a-f]{64}$'),
    execution_id        UUID NOT NULL
                            CONSTRAINT uq_migration_attempt_execution UNIQUE,
    postgres_version    TEXT NOT NULL,
    started_at          TIMESTAMPTZ NOT NULL,
    finished_at         TIMESTAMPTZ,
    status              TEXT NOT NULL
                            CONSTRAINT ck_migration_attempt_status
                            CHECK (status IN (
                                'running', 'succeeded', 'failed', 'interrupted',
                                'baseline_verified'
                            )),
    error_message       TEXT,
    result_summary      TEXT,
    CONSTRAINT ck_migration_attempt_lifecycle CHECK (
        (status = 'running' AND finished_at IS NULL)
        OR (status <> 'running' AND finished_at IS NOT NULL)
    )
);

CREATE UNIQUE INDEX uq_migration_attempt_terminal
    ON migration_control.migration_attempt (migration_id)
    WHERE status IN ('succeeded', 'baseline_verified');

CREATE INDEX idx_migration_attempt_history
    ON migration_control.migration_attempt (migration_id, started_at DESC);

COMMENT ON SCHEMA migration_control IS
    'Tentativas e checksums de migrations; baseline_verified nao afirma execucao historica.';
