-- 004 (olist_ops): conversas com o Agente Executivo e memória entre conversas.
--
-- Aditiva e idempotente: só acrescenta uma tabela e uma coluna opcional em agentes.casos.
-- Nenhuma tabela é apagada e nenhum dado existente é alterado; perguntas antigas ficam sem conversa.
--
-- Uma conversa agrupa as perguntas (E2) e resumos (E1) de uma sessão. Ao encerrar, o backend grava em
-- `memoria` o que foi perguntado e a conclusão de cada resposta (montado das manchetes, sem LLM).
-- As próximas conversas recebem essas memórias como contexto. "Esquecer" não apaga: marca esquecida_em,
-- a memória deixa de ser usada e o registro continua auditável.

CREATE TABLE IF NOT EXISTS agentes.conversas (
    id            text PRIMARY KEY,
    usuario       text NOT NULL,
    criada_em     timestamptz NOT NULL DEFAULT now(),
    encerrada_em  timestamptz,
    esquecida_em  timestamptz,
    memoria       jsonb                                   -- [{pergunta, conclusao, caso_id}]
);
CREATE INDEX IF NOT EXISTS conversas_memoria_idx ON agentes.conversas (usuario, encerrada_em DESC)
    WHERE encerrada_em IS NOT NULL AND esquecida_em IS NULL;

ALTER TABLE agentes.casos ADD COLUMN IF NOT EXISTS conversa_id text REFERENCES agentes.conversas (id);
CREATE INDEX IF NOT EXISTS casos_conversa_idx ON agentes.casos (conversa_id) WHERE conversa_id IS NOT NULL;
