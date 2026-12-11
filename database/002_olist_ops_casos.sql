-- 002 (olist_ops) — Registro de casos: a "memória" da solução (Seção 8 do relatório).
--
-- Aditiva e idempotente. Não toca no schema `operational` da versão anterior.
-- Executado por scripts/setup_db.py com a credencial administrativa; o Backend usa
-- olist_ops_runtime, que só lê e insere (eventos são append-only).

CREATE SCHEMA IF NOT EXISTS agentes;

CREATE TABLE IF NOT EXISTS agentes.casos (
    id            text PRIMARY KEY,
    tipo          text NOT NULL CHECK (tipo IN ('avaliacao', 'pedido', 'pergunta', 'resumo')),
    referencia    text,
    titulo        text NOT NULL,
    status        text NOT NULL CHECK (status IN
                    ('aberto', 'em_andamento', 'aguardando_humano', 'concluido', 'falhou', 'bloqueado')),
    etapa         text,
    risco         text,
    criado_por    text NOT NULL,
    criado_em     timestamptz NOT NULL DEFAULT now(),
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    resultado     jsonb
);
CREATE INDEX IF NOT EXISTS casos_tipo_ref_idx ON agentes.casos (tipo, referencia);

-- Linha do tempo: cada passo de agente, ferramenta, guardrail ou pessoa.
CREATE TABLE IF NOT EXISTS agentes.eventos (
    id        bigserial PRIMARY KEY,
    caso_id   text NOT NULL REFERENCES agentes.casos (id),
    seq       integer NOT NULL,
    em        timestamptz NOT NULL DEFAULT now(),
    ator      text NOT NULL,
    tipo      text NOT NULL,
    dados     jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (caso_id, seq)
);

CREATE OR REPLACE FUNCTION agentes.bloquear_alteracao() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'agentes.eventos é append-only';
END $$;

DROP TRIGGER IF EXISTS eventos_append_only ON agentes.eventos;
CREATE TRIGGER eventos_append_only BEFORE UPDATE OR DELETE ON agentes.eventos
    FOR EACH ROW EXECUTE FUNCTION agentes.bloquear_alteracao();

-- Cada chamada a um agente LLM: modelo, tokens, custo estimado e duração.
CREATE TABLE IF NOT EXISTS agentes.execucoes (
    id               text PRIMARY KEY,
    caso_id          text NOT NULL REFERENCES agentes.casos (id),
    agente           text NOT NULL,
    modelo           text NOT NULL,
    status           text NOT NULL CHECK (status IN ('executando', 'concluida', 'falhou', 'bloqueada')),
    iniciada_em      timestamptz NOT NULL DEFAULT now(),
    concluida_em     timestamptz,
    tokens_entrada   integer NOT NULL DEFAULT 0,
    tokens_saida     integer NOT NULL DEFAULT 0,
    chamadas_llm     integer NOT NULL DEFAULT 0,
    chamadas_ferramenta integer NOT NULL DEFAULT 0,
    custo_usd        numeric(12, 6) NOT NULL DEFAULT 0,
    erro             text
);
CREATE INDEX IF NOT EXISTS execucoes_caso_idx ON agentes.execucoes (caso_id);

-- Contatos simulados com seller e cliente (nenhuma mensagem é enviada de verdade).
CREATE TABLE IF NOT EXISTS agentes.contatos (
    id          bigserial PRIMARY KEY,
    caso_id     text NOT NULL REFERENCES agentes.casos (id),
    parte       text NOT NULL CHECK (parte IN ('seller', 'cliente')),
    referencia  text NOT NULL,
    mensagem    text NOT NULL,
    canal       text NOT NULL DEFAULT 'simulado',
    em          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS contatos_ref_idx ON agentes.contatos (parte, referencia);

-- Fila de supervisão humana (escalonamentos previstos no relatório).
CREATE TABLE IF NOT EXISTS agentes.aprovacoes (
    id           bigserial PRIMARY KEY,
    caso_id      text NOT NULL REFERENCES agentes.casos (id),
    responsavel  text NOT NULL,
    motivo       text NOT NULL,
    proposta     jsonb NOT NULL DEFAULT '{}'::jsonb,
    status       text NOT NULL DEFAULT 'pendente' CHECK (status IN ('pendente', 'aprovada', 'rejeitada')),
    criada_em    timestamptz NOT NULL DEFAULT now(),
    decidida_por text,
    decidida_em  timestamptz,
    nota         text
);
CREATE INDEX IF NOT EXISTS aprovacoes_status_idx ON agentes.aprovacoes (status);
