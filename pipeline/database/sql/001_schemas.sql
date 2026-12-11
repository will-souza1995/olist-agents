BEGIN;

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS curated;

COMMENT ON SCHEMA raw IS
    'Valores de origem preservados e metadados de ingestao.';
COMMENT ON SCHEMA staging IS
    'Registros tipados e validados, rastreaveis ate RAW.';
COMMENT ON SCHEMA curated IS
    'Modelo relacional preparado para consultas e analises.';

COMMIT;
