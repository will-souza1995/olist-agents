-- 005 (olist_ops): casos de engenharia (Agente de QA e, depois, Sec e Dev).
--
-- Aditiva e idempotente: só amplia os tipos de caso permitidos. Os agentes de engenharia ficam
-- no mesmo registro auditável da operação (eventos append-only, custo dentro do orçamento),
-- mas fora da fila humana de atendimento.
ALTER TABLE agentes.casos DROP CONSTRAINT IF EXISTS casos_tipo_check;
ALTER TABLE agentes.casos ADD CONSTRAINT casos_tipo_check CHECK (tipo IN
    ('avaliacao', 'pedido', 'pergunta', 'resumo', 'engenharia'));
