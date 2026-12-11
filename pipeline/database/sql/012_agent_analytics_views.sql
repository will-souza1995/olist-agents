-- 012 — Views analíticas minimizadas para as ferramentas dos agentes.
--
-- Aditiva: cria somente views em CURATED; não altera tabelas nem dados.
-- Objetivo: ser a ÚNICA superfície de leitura da role analítica read-only.
-- Minimização: não expõe order_id, customer_id, seller_id, product_id, cidade,
-- CEP, geolocalização nem texto de avaliações. Apenas datas no nível de dia,
-- status, métricas derivadas e flags de qualidade temporal.
--
-- Regras de cálculo (MASTER-012):
-- * atraso principal = data-calendário entregue - data-calendário estimada (dias);
-- * sensibilidade = diferença aritmética entre timestamps em dias, sem afirmar
--   que representa tempo físico (TIMESTAMP WITHOUT TIME ZONE);
-- * inconsistências temporais são sinalizadas por tipo; nada é corrigido.
--
-- Grants NÃO ficam aqui: são concedidos pelo script de provisionamento à role
-- analítica explicitamente configurada.
BEGIN;

CREATE VIEW curated.agent_order_delivery AS
WITH items AS (
    SELECT order_id,
           count(*)::integer                  AS items_count,
           count(DISTINCT seller_id)::integer AS sellers_count,
           sum(price)                         AS price_total,
           sum(freight_value)                 AS freight_total
      FROM curated.order_items
     GROUP BY order_id
), reviews AS (
    SELECT order_id,
           avg(review_score)::numeric(4, 2) AS review_score,
           min(review_score)::smallint      AS min_review_score,
           count(*)::integer                AS review_count
      FROM curated.order_reviews
     GROUP BY order_id
)
SELECT date_trunc('month', o.order_purchase_timestamp)::date AS purchase_month,
       o.order_purchase_timestamp::date                     AS purchase_date,
       o.order_status,
       o.order_delivered_customer_date IS NOT NULL          AS has_delivered_date,
       o.order_estimated_delivery_date::date                AS estimated_date,
       o.order_delivered_customer_date::date                AS delivered_date,
       (o.order_delivered_customer_date::date
          - o.order_estimated_delivery_date::date)          AS delay_days,
       extract(epoch FROM (o.order_delivered_customer_date
          - o.order_estimated_delivery_date)) / 86400.0     AS delay_days_timestamp,
       (o.order_delivered_customer_date::date
          - o.order_purchase_timestamp::date)               AS delivery_days,
       (o.order_estimated_delivery_date::date
          - o.order_purchase_timestamp::date)               AS promised_days,
       (o.order_delivered_carrier_date::date
          - o.order_approved_at::date)                      AS handling_days,
       (o.order_delivered_customer_date::date
          - o.order_delivered_carrier_date::date)           AS carrier_days,
       coalesce(o.order_approved_at < o.order_purchase_timestamp, false)
                                                            AS approved_before_purchase,
       coalesce(o.order_delivered_carrier_date < o.order_approved_at, false)
                                                            AS carrier_before_approval,
       coalesce(o.order_delivered_customer_date < o.order_delivered_carrier_date, false)
                                                            AS delivered_before_carrier,
       i.items_count,
       i.sellers_count,
       i.price_total,
       i.freight_total,
       r.review_score,
       r.min_review_score,
       coalesce(r.review_count, 0)                          AS review_count
  FROM curated.orders AS o
  LEFT JOIN items   AS i ON i.order_id = o.order_id
  LEFT JOIN reviews AS r ON r.order_id = o.order_id;

COMMENT ON VIEW curated.agent_order_delivery IS
    'Uma linha por pedido, sem identificadores; base das ferramentas read-only dos agentes.';

CREATE VIEW curated.agent_item_category AS
SELECT date_trunc('month', o.order_purchase_timestamp)::date AS purchase_month,
       o.order_status,
       coalesce(c.product_category_name_english, p.product_category_name, 'sem_categoria')
                                                            AS category,
       (o.order_delivered_customer_date::date
          - o.order_estimated_delivery_date::date)          AS delay_days,
       oi.price,
       oi.freight_value
  FROM curated.order_items AS oi
  JOIN curated.orders AS o ON o.order_id = oi.order_id
  JOIN curated.products AS p ON p.product_id = oi.product_id
  LEFT JOIN curated.product_categories AS c
         ON c.product_category_name = p.product_category_name;

COMMENT ON VIEW curated.agent_item_category IS
    'Uma linha por item de pedido com categoria e atraso do pedido; unidade = item, não pedido.';

COMMIT;
