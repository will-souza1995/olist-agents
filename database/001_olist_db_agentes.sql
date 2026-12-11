-- 001 (olist_db) — Superfície de leitura dos agentes + base de conhecimento (RAG).
--
-- Aditiva e idempotente: NÃO altera as tabelas RAW/STAGING/CURATED. Cria:
--   * schema agentes      → views/materialized views que as ferramentas leem;
--   * schema conhecimento → trechos de políticas e de avaliações com embeddings.
--
-- LGPD / minimização:
--   * os identificadores do dataset já são pseudônimos (hashes) publicados pela Olist;
--   * as views não expõem cidade, CEP, latitude/longitude nem dados de pagamento do cliente;
--   * o texto das avaliações entra no índice de conhecimento só depois de passar pela
--     redação de dados pessoais (feita em Python, ver olist_agents/pii.py).
-- Executado por scripts/setup_db.py com a credencial administrativa (nunca pelo Backend).

CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS agentes;
CREATE SCHEMA IF NOT EXISTS conhecimento;

-- UF → região (usada para classificar a rota do pedido).
CREATE OR REPLACE FUNCTION agentes.regiao(uf text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN uf IN ('AC','AM','AP','PA','RO','RR','TO') THEN 'Norte'
        WHEN uf IN ('AL','BA','CE','MA','PB','PE','PI','RN','SE') THEN 'Nordeste'
        WHEN uf IN ('DF','GO','MS','MT') THEN 'Centro-Oeste'
        WHEN uf IN ('ES','MG','RJ','SP') THEN 'Sudeste'
        WHEN uf IN ('PR','RS','SC') THEN 'Sul'
    END
$$;

-- Um pedido por linha, com o que é necessário para analisar um caso.
CREATE OR REPLACE VIEW agentes.pedidos AS
SELECT o.order_id,
       o.order_status                    AS status,
       o.order_purchase_timestamp        AS comprado_em,
       o.order_approved_at               AS aprovado_em,
       o.order_delivered_carrier_date    AS postado_em,
       o.order_delivered_customer_date   AS entregue_em,
       o.order_estimated_delivery_date   AS prometido_para,
       c.customer_unique_id              AS cliente_id,
       c.customer_state                  AS uf_cliente
  FROM curated.orders o
  JOIN curated.customers c ON c.customer_id = o.customer_id;

CREATE OR REPLACE VIEW agentes.itens AS
SELECT oi.order_id,
       oi.order_item_id                  AS item,
       oi.seller_id,
       s.seller_state                    AS uf_seller,
       oi.shipping_limit_date            AS limite_postagem,
       oi.price                          AS preco,
       oi.freight_value                  AS frete,
       coalesce(pc.product_category_name_english, p.product_category_name, 'sem_categoria') AS categoria,
       p.product_weight_g                AS peso_g
  FROM curated.order_items oi
  JOIN curated.sellers s  ON s.seller_id = oi.seller_id
  JOIN curated.products p ON p.product_id = oi.product_id
  LEFT JOIN curated.product_categories pc ON pc.product_category_name = p.product_category_name;

CREATE OR REPLACE VIEW agentes.avaliacoes AS
SELECT r.review_id,
       r.order_id,
       r.review_score             AS nota,
       r.review_comment_title     AS titulo,
       r.review_comment_message   AS comentario,
       r.review_creation_date     AS criada_em,
       r.review_answer_timestamp  AS respondida_em
  FROM curated.order_reviews r;

-- Fato de entrega por pedido entregue (base das métricas agregadas). Materializada porque
-- os dados são históricos e estáticos: as ferramentas respondem em milissegundos.
DROP MATERIALIZED VIEW IF EXISTS agentes.entregas;
CREATE MATERIALIZED VIEW agentes.entregas AS
WITH it AS (
    SELECT order_id,
           min(limite_postagem)             AS limite_postagem,
           count(*)                         AS itens,
           count(DISTINCT seller_id)        AS sellers,
           (array_agg(uf_seller ORDER BY item))[1] AS uf_seller,
           (array_agg(categoria ORDER BY preco DESC))[1] AS categoria,
           sum(preco)                       AS valor_itens
      FROM agentes.itens GROUP BY order_id
), rv AS (
    SELECT order_id, min(nota) AS nota FROM agentes.avaliacoes GROUP BY order_id
)
SELECT p.order_id,
       date_trunc('month', p.comprado_em)::date              AS mes,
       p.uf_cliente,
       it.uf_seller,
       agentes.regiao(p.uf_cliente)                          AS regiao_cliente,
       CASE WHEN it.uf_seller = p.uf_cliente THEN 'mesmo_estado'
            WHEN agentes.regiao(it.uf_seller) = agentes.regiao(p.uf_cliente) THEN 'mesma_regiao'
            ELSE 'entre_regioes' END                         AS rota,
       it.categoria,
       it.sellers,
       it.valor_itens,
       (p.entregue_em::date - p.prometido_para::date)        AS atraso_dias,
       (p.entregue_em::date > p.prometido_para::date)        AS atrasado,
       (p.postado_em > it.limite_postagem)                   AS postou_fora_prazo,
       (p.postado_em::date - p.aprovado_em::date)            AS dias_ate_postar,
       (p.entregue_em::date - p.postado_em::date)            AS dias_transporte,
       (p.prometido_para::date - p.comprado_em::date)        AS dias_prometidos,
       rv.nota
  FROM agentes.pedidos p
  JOIN it ON it.order_id = p.order_id
  LEFT JOIN rv ON rv.order_id = p.order_id
 WHERE p.status = 'delivered' AND p.entregue_em IS NOT NULL;

CREATE INDEX IF NOT EXISTS entregas_uf_idx ON agentes.entregas (uf_cliente);
CREATE INDEX IF NOT EXISTS entregas_mes_idx ON agentes.entregas (mes);

-- Base de conhecimento ------------------------------------------------------------
-- Políticas e guias (documentos versionados em olist_agents/knowledge/politicas).
CREATE TABLE IF NOT EXISTS conhecimento.documentos (
    id           bigserial PRIMARY KEY,
    fonte        text NOT NULL,
    secao        text NOT NULL,
    texto        text NOT NULL,
    embedding    vector(1536),
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    UNIQUE (fonte, secao)
);

-- Comentários de avaliações negativas (nota 1 a 3), já com dados pessoais redigidos.
CREATE TABLE IF NOT EXISTS conhecimento.avaliacoes (
    review_id   text PRIMARY KEY,
    order_id    text NOT NULL,
    nota        smallint NOT NULL,
    uf_cliente  char(2),
    criada_em   date,
    texto       text NOT NULL,
    embedding   vector(1536)
);

CREATE INDEX IF NOT EXISTS conhecimento_avaliacoes_uf_idx ON conhecimento.avaliacoes (uf_cliente);
CREATE INDEX IF NOT EXISTS conhecimento_avaliacoes_fts_idx
    ON conhecimento.avaliacoes USING gin (to_tsvector('portuguese', texto));
CREATE INDEX IF NOT EXISTS conhecimento_documentos_fts_idx
    ON conhecimento.documentos USING gin (to_tsvector('portuguese', texto));
CREATE INDEX IF NOT EXISTS conhecimento_avaliacoes_vec_idx
    ON conhecimento.avaliacoes USING hnsw (embedding vector_cosine_ops);
