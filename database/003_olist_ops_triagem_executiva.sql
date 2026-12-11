-- 003 (olist_ops): triagem e delegação pelo Agente Executivo (docs/07-triagem-executiva-spec.md).
--
-- Aditiva e idempotente: só acrescenta colunas (com padrão), tabelas e valores permitidos.
-- Nenhuma tabela é apagada e nenhum dado existente é alterado; casos antigos continuam válidos.
--
-- Contratos (nomes do projeto anterior → tabelas daqui):
--   Case           → agentes.casos          (ganha origem, data histórica, prioridade, natureza…)
--   AgentRequest   → agentes.solicitacoes   (nova: decisão de delegação validada pelo Backend)
--   AgentExecution → agentes.execucoes      (ganha solicitacao_id, modo, tentativa)
--   AgentResponse  → agentes.respostas      (nova, append-only: saída + evidências)
--   eventos        → ganham colunas de correlação (solicitacao_id, execucao_id)

-- ---- rodadas de reprodução histórica ---------------------------------------------------
CREATE TABLE IF NOT EXISTS agentes.rodadas (
    id              text PRIMARY KEY,
    inicio_simulado timestamp NOT NULL,          -- data do dataset (sem fuso: dado histórico)
    relogio         timestamp NOT NULL,          -- momento simulado do último evento processado
    cursor_ref      text,                        -- desempate do cursor (referência do último evento)
    limite          integer NOT NULL CHECK (limite BETWEEN 1 AND 20),
    intervalo_s     integer NOT NULL DEFAULT 4 CHECK (intervalo_s BETWEEN 0 AND 120),
    processados     integer NOT NULL DEFAULT 0,
    status          text NOT NULL CHECK (status IN ('rodando', 'pausada', 'concluida', 'interrompida')),
    motivo_fim      text,
    criada_por      text NOT NULL,
    criada_em       timestamptz NOT NULL DEFAULT now(),
    atualizada_em   timestamptz NOT NULL DEFAULT now()
);

-- ---- Case ---------------------------------------------------------------------------------
ALTER TABLE agentes.casos ADD COLUMN IF NOT EXISTS origem text NOT NULL DEFAULT 'manual';
ALTER TABLE agentes.casos ADD COLUMN IF NOT EXISTS data_historica timestamp;
ALTER TABLE agentes.casos ADD COLUMN IF NOT EXISTS rodada_id text REFERENCES agentes.rodadas (id);
ALTER TABLE agentes.casos ADD COLUMN IF NOT EXISTS prioridade text;
ALTER TABLE agentes.casos ADD COLUMN IF NOT EXISTS natureza text;
ALTER TABLE agentes.casos ADD COLUMN IF NOT EXISTS responsavel_atual text;
ALTER TABLE agentes.casos ADD COLUMN IF NOT EXISTS versao integer NOT NULL DEFAULT 1;

ALTER TABLE agentes.casos DROP CONSTRAINT IF EXISTS casos_status_check;
ALTER TABLE agentes.casos ADD CONSTRAINT casos_status_check CHECK (status IN
    ('aberto', 'recebido', 'em_triagem', 'delegado', 'em_investigacao', 'em_avaliacao', 'em_andamento',
     'aguardando_humano', 'concluido', 'falhou', 'bloqueado'));
ALTER TABLE agentes.casos DROP CONSTRAINT IF EXISTS casos_origem_check;
ALTER TABLE agentes.casos ADD CONSTRAINT casos_origem_check CHECK (origem IN
    ('manual', 'reproducao_historica', 'pergunta_diretoria'));
ALTER TABLE agentes.casos DROP CONSTRAINT IF EXISTS casos_prioridade_check;
ALTER TABLE agentes.casos ADD CONSTRAINT casos_prioridade_check CHECK (prioridade IS NULL OR prioridade IN
    ('alta', 'media', 'baixa'));
CREATE INDEX IF NOT EXISTS casos_rodada_idx ON agentes.casos (rodada_id);

-- ---- AgentRequest -------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agentes.solicitacoes (
    id                 text PRIMARY KEY,
    caso_id            text NOT NULL REFERENCES agentes.casos (id),
    ordem              integer NOT NULL CHECK (ordem BETWEEN 1 AND 2),
    solicitante        text NOT NULL,             -- 'executivo' ou 'humano:<id>'
    destinatario       text NOT NULL CHECK (destinatario IN ('jornada', 'logistico')),
    modo               text,                      -- J1, L1, L3, J2 (definido pelo Backend)
    natureza           text NOT NULL,
    prioridade         text NOT NULL CHECK (prioridade IN ('alta', 'media', 'baixa')),
    objetivo           text NOT NULL,
    pergunta           text NOT NULL,
    justificativa      text NOT NULL,
    execucao_origem_id text REFERENCES agentes.execucoes (id),
    validacao          jsonb NOT NULL DEFAULT '{}'::jsonb,
    status             text NOT NULL CHECK (status IN ('criada', 'recusada', 'em_execucao', 'respondida', 'falhou')),
    resposta_id        text,
    criada_em          timestamptz NOT NULL DEFAULT now(),
    atualizada_em      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS solicitacoes_caso_idx ON agentes.solicitacoes (caso_id);

-- ---- AgentExecution -----------------------------------------------------------------------
ALTER TABLE agentes.execucoes ADD COLUMN IF NOT EXISTS solicitacao_id text REFERENCES agentes.solicitacoes (id);
ALTER TABLE agentes.execucoes ADD COLUMN IF NOT EXISTS modo text;
ALTER TABLE agentes.execucoes ADD COLUMN IF NOT EXISTS tentativa integer NOT NULL DEFAULT 1;

-- ---- AgentResponse (append-only) -----------------------------------------------------------
CREATE TABLE IF NOT EXISTS agentes.respostas (
    id              text PRIMARY KEY,
    caso_id         text NOT NULL REFERENCES agentes.casos (id),
    solicitacao_id  text NOT NULL REFERENCES agentes.solicitacoes (id),
    execucao_id     text NOT NULL REFERENCES agentes.execucoes (id),
    agente          text NOT NULL,
    modo            text NOT NULL,
    saida           jsonb NOT NULL,
    evidencias      jsonb NOT NULL DEFAULT '[]'::jsonb,
    exige_humano    boolean NOT NULL DEFAULT false,
    status_tecnico  text NOT NULL CHECK (status_tecnico IN ('valida', 'recusada_pelo_guardrail')),
    criada_em       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS respostas_caso_idx ON agentes.respostas (caso_id);

CREATE OR REPLACE FUNCTION agentes.somente_insercao() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'agentes.% é append-only', TG_TABLE_NAME;
END $$;

DROP TRIGGER IF EXISTS respostas_append_only ON agentes.respostas;
CREATE TRIGGER respostas_append_only BEFORE UPDATE OR DELETE ON agentes.respostas
    FOR EACH ROW EXECUTE FUNCTION agentes.somente_insercao();

-- ---- eventos: correlação -------------------------------------------------------------------
-- (ADD COLUMN com valor nulo não reescreve linhas nem dispara o trigger de append-only.)
ALTER TABLE agentes.eventos ADD COLUMN IF NOT EXISTS solicitacao_id text;
ALTER TABLE agentes.eventos ADD COLUMN IF NOT EXISTS execucao_id text;
