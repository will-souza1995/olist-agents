# Missão 017 — Contrato de Dados RAW → STAGING

**Estado:** contrato consolidado com as decisões aprovadas na Missão 017-B; ainda não implementado.  
**Escopo:** contrato por coluna para as 52 colunas de negócio dos nove CSVs Olist.

## 1. Objetivo e limites

Definir como ler cada string preservada em RAW, validar e converter para a tabela STAGING correspondente, sem apagar a linha original. O relatório propõe tipos e regras; não implementa transformação, não altera SQL e não autoriza a promoção para CURATED.

Regras invariáveis:

- RAW permanece imutável: colunas de origem são `TEXT NOT NULL`; `''`, `NULL` literal, `\N` literal, acentos, espaços e demais strings não são normalizados.
- Uma linha de STAGING corresponde a uma linha RAW e conserva `source_file_id` e `source_row_number`, mesmo se inválida.
- Texto é copiado sem trim, correção de caixa, tradução, substituição ou correção ortográfica.
- Conversão inválida em coluna tipada resulta em SQL `NULL` nessa coluna, erro com `column` e `code`, e estado `invalid`. Nunca incluir o valor rejeitado, dado pessoal ou texto de avaliação em erro/log.
- Vazio só vira SQL `NULL` quando listado como ausência opcional abaixo. `NULL` e `\N` literais não são tokens de nulo por padrão.
- Estados recomendados: `valid` quando todas as regras passam; `warning` para anomalia preservada que exige decisão; `invalid` para falha de valor/regra impeditiva. Prioridade agregada: `invalid` > `warning` > `valid`.

## 2. Fontes consultadas e evidência

- `AGENTS.md` e decisões do projeto em `database/README.md`.
- `database/sql/002_raw_tables.sql`, `003_staging_tables.sql`, `004_curated_tables.sql`.
- `src/ingestion/manifest.py`, `src/ingestion/archive.py`, `src/ingestion/loader.py`.
- `docs/data-quality/mission-016-report.md` e o ZIP original.
- Missão 016 confirmou comparação integral de 1.550.922 registros CSV↔RAW sem diferença, rastreabilidade completa e PostgreSQL 18.7.
- Perfil numérico do ZIP: coordenadas com até 20 casas decimais em latitude e 16 em longitude; valores monetários com até 2 casas; pesos/dimensões de produto sem parte decimal. Maior valor absoluto observado: latitude 45.06593318269697, longitude 121.10539381057764, preço 6.735,00, frete 409,68, pagamento 13.664,08 e peso 40.425 g. Estes números são estatísticas de origem, não limites de domínio por si só.
- Todos os pontos estão dentro dos limites globais de latitude/longitude, mas 42 estão fora do retângulo aproximado de referência do Brasil (latitude −34..6, longitude −74..−34). A caixa é somente um alerta exploratório, não uma fronteira oficial nem regra de rejeição.
- `order_estimated_delivery_date` tem horário `00:00:00` em todos os registros observados. A decisão aprovada mantém `TIMESTAMP WITHOUT TIME ZONE` e exige validar/preservar o timestamp completo.
- Os únicos vazios observados estão em comentários/títulos de avaliações, datas de ciclo de vida de pedidos e oito colunas de produto, conforme a Missão 016. Não foram encontrados valores exatos `NULL` ou `\N` no dataset atual.

## 3. Convenções da matriz

- Todas as colunas de origem são `TEXT` em RAW.
- `TEXT exato` significa copiar a string sem trim ou normalização.
- Em colunas de texto obrigatórias, um futuro `''` permanece `''` na coluna TEXT e gera `empty_required_value`/`invalid`; não há falha de conversão de tipo.
- Nas colunas numéricas ou temporais obrigatórias, `''` ou valor impossível de converter vira SQL `NULL` na coluna tipada e gera erro `invalid`.
- Para as colunas opcionais aprovadas, `''` vira SQL `NULL` sem erro. A lista é fechada: não aplicar `NULLIF` global.
- Prefixos CEP permanecem texto para preservar zeros à esquerda. Não são chaves.
- Tipos aprovados para STAGING são compatíveis com o propósito tipado. Divergências entre o tipo aprovado e o DDL existente estão destacadas na seção 10; este relatório não altera os SQLs.

## 4. Matriz das 52 colunas

### Customers — `olist_customers_dataset.csv` (5 colunas)

| Coluna | RAW | STAGING aprovado (DDL atual indicado quando diverge) | Conversão e validação | Ausência (`''`) |
|---|---|---|---|---|
| `customer_id` | TEXT | TEXT (TEXT) | Texto exato; obrigatório; não impor novo formato/uniqueness. | Manter `''`; `empty_required_value`, invalid. |
| `customer_unique_id` | TEXT | TEXT (TEXT) | Texto exato; obrigatório; repetição observada é permitida, não é PK. | Manter `''`; `empty_required_value`, invalid. |
| `customer_zip_code_prefix` | TEXT | TEXT (TEXT) | Preservar zeros; exatamente 5 dígitos ASCII; sem cast numérico. Erro `invalid_cep` ou `max_length_exceeded`. | Manter `''`; invalid com `empty_required_value`/`invalid_cep`. |
| `customer_city` | TEXT | TEXT (TEXT) | Texto exato, incluindo acentos e espaços; não traduzir nem normalizar. | Manter `''`; invalid, pois nenhum vazio foi observado e o campo é necessário ao registro. |
| `customer_state` | TEXT | TEXT (TEXT) | Texto exato; validar contra as 27 siglas oficiais de UF brasileiras. | Manter `''`; `empty_required_value`, invalid. |

### Geolocation — `olist_geolocation_dataset.csv` (5 colunas)

| Coluna | RAW | STAGING aprovado (DDL atual indicado quando diverge) | Conversão e validação | Ausência (`''`) |
|---|---|---|---|---|
| `geolocation_zip_code_prefix` | TEXT | TEXT (TEXT) | Texto com 5 dígitos ASCII; preservar zeros; CEP não é chave. | Manter `''`; invalid. |
| `geolocation_lat` | TEXT | `NUMERIC(23,20)` (DDL atual: `NUMERIC`) | Conversão decimal exata, sem float nem arredondamento. Faixa global válida −90..90; coordenada fora da caixa aproximada do Brasil gera `outside_expected_geography`/warning, não rejeição. A precisão aprovada cobre as 20 casas observadas. | SQL `NULL` + `empty_required_value`, invalid. |
| `geolocation_lng` | TEXT | `NUMERIC(23,20)` (DDL atual: `NUMERIC`) | Conversão decimal exata, sem float nem arredondamento. Faixa global válida −180..180; caixa aproximada apenas exploratória. A precisão aprovada mantém a escala comum às coordenadas. | SQL `NULL` + `empty_required_value`, invalid. |
| `geolocation_city` | TEXT | TEXT (TEXT) | Texto exato; acentos, vírgulas e espaços são conteúdo válido. | Manter `''`; invalid se surgir, pois não há regra aprovada de vazio opcional. |
| `geolocation_state` | TEXT | TEXT (TEXT) | Texto exato; validar sigla oficial de UF. | Manter `''`; `empty_required_value`, invalid. |

### Order items — `olist_order_items_dataset.csv` (7 colunas)

| Coluna | RAW | STAGING aprovado (DDL atual indicado quando diverge) | Conversão e validação | Ausência (`''`) |
|---|---|---|---|---|
| `order_id` | TEXT | TEXT (TEXT) | Texto exato; referência obrigatória a pedido existente. | Manter `''`; invalid. |
| `order_item_id` | TEXT | INTEGER (INTEGER) | Inteiro decimal exato; valor positivo. | SQL `NULL` + `empty_required_value`, invalid. |
| `product_id` | TEXT | TEXT (TEXT) | Texto exato; referência obrigatória a produto existente. | Manter `''`; invalid. |
| `seller_id` | TEXT | TEXT (TEXT) | Texto exato; referência obrigatória a vendedor existente. | Manter `''`; invalid. |
| `shipping_limit_date` | TEXT | TIMESTAMP WITHOUT TIME ZONE (igual) | Formato observado `YYYY-MM-DD HH:MM:SS`; não atribuir fuso. | SQL `NULL` + `empty_required_value`, invalid. |
| `price` | TEXT | `NUMERIC(12,2)` (DDL atual: `NUMERIC`) | Decimal exato, sem float nem arredondamento; escala 2 aprovada; não negativo. Precisão 12 dá folga sobre o máximo observado. Escala/precisão excedida gera erro. | SQL `NULL` + `empty_required_value`, invalid. |
| `freight_value` | TEXT | `NUMERIC(12,2)` (DDL atual: `NUMERIC`) | Decimal exato, sem float nem arredondamento; escala 2 aprovada; não negativo. Excesso de escala/precisão gera erro, nunca round. | SQL `NULL` + `empty_required_value`, invalid. |

### Order payments — `olist_order_payments_dataset.csv` (5 colunas)

| Coluna | RAW | STAGING aprovado (DDL atual indicado quando diverge) | Conversão e validação | Ausência (`''`) |
|---|---|---|---|---|
| `order_id` | TEXT | TEXT (TEXT) | Texto exato; referência obrigatória a pedido existente quando há linha de pagamento. | Manter `''`; invalid. |
| `payment_sequential` | TEXT | INTEGER (INTEGER) | Inteiro decimal; sequência positiva. | SQL `NULL` + `empty_required_value`, invalid. |
| `payment_type` | TEXT | TEXT (TEXT) | Texto exato; domínio observado: `boleto`, `credit_card`, `debit_card`, `not_defined`, `voucher`. `not_defined` não é vazio nem nulo. | Manter `''`; invalid; valor fora do domínio requer `invalid_enum`. |
| `payment_installments` | TEXT | INTEGER (INTEGER) | Inteiro decimal; não negativo; não inferir parcelas ausentes. | SQL `NULL` + `empty_required_value`, invalid. |
| `payment_value` | TEXT | `NUMERIC(12,2)` (DDL atual: `NUMERIC`) | Decimal exato, sem float nem arredondamento; escala 2 aprovada; não negativo. Excesso de escala/precisão gera erro. | SQL `NULL` + `empty_required_value`, invalid. |

### Order reviews — `olist_order_reviews_dataset.csv` (7 colunas)

| Coluna | RAW | STAGING aprovado (DDL atual indicado quando diverge) | Conversão e validação | Ausência (`''`) |
|---|---|---|---|---|
| `review_id` | TEXT | TEXT (TEXT) | Texto exato; repetição observada, portanto não assumir unicidade nesta camada. | Manter `''`; invalid. |
| `order_id` | TEXT | TEXT (TEXT) | Texto exato; referência obrigatória a pedido existente para cada avaliação. | Manter `''`; invalid. |
| `review_score` | TEXT | SMALLINT (SMALLINT) | Inteiro entre 1 e 5. | SQL `NULL` + `empty_required_value`, invalid. |
| `review_comment_title` | TEXT | TEXT (TEXT) | Texto exato; nunca incluir o conteúdo em mensagens de erro/log. | SQL `NULL`, ausência opcional aprovada, sem erro. |
| `review_comment_message` | TEXT | TEXT (TEXT) | Texto exato, incluindo vírgulas e quebras de linha; minimizar exposição. | SQL `NULL`, ausência opcional aprovada, sem erro. |
| `review_creation_date` | TEXT | TIMESTAMP WITHOUT TIME ZONE (igual) | Interpretar timestamp sem fuso; datas inválidas geram `invalid_timestamp`. | SQL `NULL` + `empty_required_value`, invalid; vazio não observado. |
| `review_answer_timestamp` | TEXT | TIMESTAMP WITHOUT TIME ZONE (igual) | Interpretar timestamp sem fuso; não corrigir sequência. | SQL `NULL` + `empty_required_value`, invalid; vazio não observado. |

### Orders — `olist_orders_dataset.csv` (8 colunas)

| Coluna | RAW | STAGING aprovado (DDL atual indicado quando diverge) | Conversão e validação | Ausência (`''`) |
|---|---|---|---|---|
| `order_id` | TEXT | TEXT (TEXT) | Texto exato; chave observada sem duplicidade em Orders. | Manter `''`; invalid. |
| `customer_id` | TEXT | TEXT (TEXT) | Texto exato; referência obrigatória a customer existente. | Manter `''`; invalid. |
| `order_status` | TEXT | TEXT (TEXT) | Texto exato; domínio observado: `approved`, `canceled`, `created`, `delivered`, `invoiced`, `processing`, `shipped`, `unavailable`. | Manter `''`; invalid. Valor desconhecido deve gerar `invalid_enum`, não ser normalizado. |
| `order_purchase_timestamp` | TEXT | TIMESTAMP WITHOUT TIME ZONE (igual) | Formato observado `YYYY-MM-DD HH:MM:SS`; obrigatório. | SQL `NULL` + `empty_required_value`, invalid. |
| `order_approved_at` | TEXT | TIMESTAMP WITHOUT TIME ZONE (igual) | Timestamp sem fuso. A sequência deve ser comparada com a compra. | SQL `NULL`; vazio permitido em `created` e `canceled`; em outros status, `unexpected_missing_value` (14 ocorrências em `delivered`). |
| `order_delivered_carrier_date` | TEXT | TIMESTAMP WITHOUT TIME ZONE (igual) | Timestamp sem fuso; comparar com aprovação e entrega. | SQL `NULL`; vazio permitido antes de expedição e em `canceled`/`unavailable`; em `shipped`/`delivered`, `unexpected_missing_value` (2 em `delivered`). |
| `order_delivered_customer_date` | TEXT | TIMESTAMP WITHOUT TIME ZONE (igual) | Timestamp sem fuso; comparar com envio. | SQL `NULL`; permitido quando status não é `delivered`; para `delivered`, `unexpected_missing_value` (8 ocorrências). |
| `order_estimated_delivery_date` | TEXT | TIMESTAMP WITHOUT TIME ZONE (igual) | Validar o timestamp completo e manter a hora; não converter para DATE nem descartar componente horário. | SQL `NULL` + `empty_required_value`, invalid. |

### Products — `olist_products_dataset.csv` (9 colunas)

| Coluna | RAW | STAGING aprovado (DDL atual indicado quando diverge) | Conversão e validação | Ausência (`''`) |
|---|---|---|---|---|
| `product_id` | TEXT | TEXT (TEXT) | Texto exato; chave observada sem duplicidade. | Manter `''`; invalid. |
| `product_category_name` | TEXT | TEXT (TEXT) | Texto exato; união de categorias sem tradução deve ser mantida na CURATED. | SQL `NULL`, vazio opcional aprovado; categoria ausente não é erro por si só. |
| `product_name_lenght` | TEXT | INTEGER (INTEGER) | Inteiro não negativo; manter grafia original do CSV/RAW/STAGING. | SQL `NULL`, ausência opcional aprovada. |
| `product_description_lenght` | TEXT | INTEGER (INTEGER) | Inteiro não negativo; manter grafia original do CSV/RAW/STAGING. | SQL `NULL`, ausência opcional aprovada. |
| `product_photos_qty` | TEXT | INTEGER (INTEGER) | Inteiro não negativo. | SQL `NULL`, ausência opcional aprovada. |
| `product_weight_g` | TEXT | INTEGER (INTEGER) | Inteiro não negativo, gramas. | SQL `NULL`, ausência opcional aprovada. |
| `product_length_cm` | TEXT | INTEGER (INTEGER) | Inteiro não negativo, centímetros. | SQL `NULL`, ausência opcional aprovada. |
| `product_height_cm` | TEXT | INTEGER (INTEGER) | Inteiro não negativo, centímetros. | SQL `NULL`, ausência opcional aprovada. |
| `product_width_cm` | TEXT | INTEGER (INTEGER) | Inteiro não negativo, centímetros. | SQL `NULL`, ausência opcional aprovada. |

### Sellers — `olist_sellers_dataset.csv` (4 colunas)

| Coluna | RAW | STAGING aprovado (DDL atual indicado quando diverge) | Conversão e validação | Ausência (`''`) |
|---|---|---|---|---|
| `seller_id` | TEXT | TEXT (TEXT) | Texto exato; chave observada sem duplicidade. | Manter `''`; invalid. |
| `seller_zip_code_prefix` | TEXT | TEXT (TEXT) | Preservar zeros; exatamente 5 dígitos ASCII; não usar como chave. | Manter `''`; invalid. |
| `seller_city` | TEXT | TEXT (TEXT) | Texto exato; sem normalizar acentos, vírgulas ou caixa. | Manter `''`; invalid se surgir. |
| `seller_state` | TEXT | TEXT (TEXT) | Texto exato; validar contra as 27 siglas oficiais de UF. | Manter `''`; invalid. |

### Product category translation — `product_category_name_translation.csv` (2 colunas)

| Coluna | RAW | STAGING aprovado (DDL atual indicado quando diverge) | Conversão e validação | Ausência (`''`) |
|---|---|---|---|---|
| `product_category_name` | TEXT | TEXT (TEXT) | Texto exato; sem tradução ou correção automática. | Manter `''`; invalid, pois não há regra opcional aprovada para linhas deste arquivo. |
| `product_category_name_english` | TEXT | TEXT (TEXT) | Texto exato conforme fonte; não traduzir novamente. | Manter `''`; invalid. |

## 5. Regras de ausência em conjunto

Somente estas colunas têm regra aprovada para `''` → SQL `NULL` sem erro:

1. `order_approved_at`, `order_delivered_carrier_date` e `order_delivered_customer_date`, com a condição por `order_status` descrita na matriz.
2. `review_comment_title` e `review_comment_message`.
3. `product_category_name`, `product_name_lenght`, `product_description_lenght`, `product_photos_qty`, `product_weight_g`, `product_length_cm`, `product_height_cm`, `product_width_cm`.

Nas datas de pedido, ausência compatível com status não cria erro. Ausência em `delivered` para aprovação (14), data de transportadora (2) ou entrega (8) deve receber `unexpected_missing_value`; os 1.359/23 casos cronológicos são validados separadamente. As 610 linhas sem categoria/dimensões textuais e as duas linhas sem medidas físicas são ausências de origem já observadas, não devem ser inventadas.

Nas demais colunas, vazio futuro não passa automaticamente para NULL: para tipo TEXT permanece `''` e recebe validação de obrigatoriedade se aplicável; para INTEGER/NUMERIC/TIMESTAMP obrigatório, coluna tipada recebe NULL e erro estável.

Se surgir texto literal `NULL`, `\N` ou outro token em uma coluna TEXT, mantê-lo como texto. Em coluna tipada, tentar apenas a conversão aprovada; se falhar, NULL tipado e erro de conversão. Não criar semântica de nulo para o token sem uma decisão por arquivo e coluna.

## 6. Precisão e conversão numérica

- Coordenadas: `NUMERIC(23,20)` aprovado. Latitude e longitude válidas precisam de até 3 dígitos inteiros para abranger a faixa global e 20 casas decimais para preservar a maior escala observada. O sinal não conta na precisão. Coordenada fora da caixa brasileira aproximada recebe warning; dentro da faixa global continua tipada.
- Monetários (`price`, `freight_value`, `payment_value`): `NUMERIC(12,2)` aprovado. A origem usa no máximo duas casas; doze dígitos dão dez posições inteiras, com margem sobre os máximos históricos. Usar `Decimal`/conversão decimal exata; nunca `float`.
- Peso e dimensões: `INTEGER`, como já define STAGING; todos os valores não vazios observados são inteiros e cabem folgadamente no tipo.
- Contadores/ordinais: `INTEGER`, exceto `review_score SMALLINT` como no DDL. Validar integralidade antes do cast. Regras positivas/não negativas estão na matriz.
- Nenhuma das 52 colunas justifica `BOOLEAN`.
- Não arredondar valor fora de `NUMERIC(23,20)`/`NUMERIC(12,2)`: registrar `invalid_numeric`, armazenar NULL tipado e preservar texto RAW. Pré-validar precisão e escala antes do cast SQL, pois o cast para `NUMERIC(p,s)` pode arredondar automaticamente.

## 7. Catálogo de validações proposto

Cada elemento de `validation_errors` deve conter pelo menos `column` e `code`. Pode incluir `related_column` e `severity`. Não deve conter valor rejeitado, texto de avaliação, dados de cliente, SQL completo ou credenciais.

| Código | Uso e condição | Severidade/estado proposto | STAGING |
|---|---|---|---|
| `empty_required_value` | `''` em campo obrigatório sem conversão possível. | Erro / `invalid` | TEXT conserva `''`; tipo não textual recebe NULL. |
| `unexpected_missing_value` | Vazio em campo condicionalmente esperado, p.ex. evento ausente em pedido `delivered`. | Erro / `invalid` | Campo temporal NULL; RAW intacta. |
| `invalid_integer` | Texto não representa inteiro exato ou excede faixa do tipo. | Erro / `invalid` | INTEGER/SMALLINT NULL. |
| `invalid_numeric` | Texto não representa decimal exato ou excede precisão/escala aprovada. | Erro / `invalid` | NUMERIC NULL; rejeitar a conversão antes de qualquer cast que arredonde. |
| `invalid_timestamp` | Texto não corresponde ao timestamp esperado ou não é data/hora válida. | Erro / `invalid` | TIMESTAMP NULL. |
| `max_length_exceeded` | CEP/UF excede limite aprovado. | Erro / `invalid` | Manter string completa em TEXT; nunca truncar. |
| `invalid_cep` | CEP não tem exatamente cinco dígitos ASCII. | Erro / `invalid` | Manter string completa em TEXT. |
| `invalid_uf` | UF não pertence ao conjunto de siglas oficiais aceito. | Erro / `invalid` | Preservar valor em TEXT. |
| `invalid_range` | Número parseável fora da faixa de domínio (coordenada, score, valor negativo proibido). | Erro / `invalid` | Proposta: NULL tipado para impedir uso acidental; RAW conserva o original. |
| `outside_expected_geography` | Coordenada globalmente válida fora da caixa aproximada do Brasil usada para exploração. | Aviso / `warning` | Preservar latitude/longitude tipadas; nunca rejeitar nem corrigir somente por esse alerta. |
| `invalid_enum` | Status ou tipo enumerado fora do domínio aprovado. | Erro / `invalid` | Preservar valor textual em STAGING e registrar erro. |
| `invalid_temporal_sequence` | Eventos válidos individualmente mas em ordem suspeita. | Aviso / `warning` | Preservar timestamps e promover conforme política específica da seção 13; não corrigir nem inferir eventos. |
| `missing_required_reference` | FK obrigatória vazia ou sem correspondência em STAGING válida. | Erro / `invalid` | Não descartar a linha; relatar chave/coluna sem valor pessoal. |
| `missing_optional_reference` | Relação opcional ausente onde a regra definida exige visibilidade. | Aviso / `warning` | Manter NULL/referência e rastreabilidade; promoção somente se o destino aceitar a relação ausente, conforme política específica da seção 13. Categoria sem tradução conhecida não é erro. |

`validation_status` é o resultado da linha, não da execução. Acumular múltiplos erros de uma linha; atualizar a linha tipada e seus erros em uma unidade transacional rastreável. O pipeline futuro deve produzir reconciliação de contagens por estado e arquivo.

## 8. Datas e anomalias temporais

Manter cada string original em RAW e fazer parse sem fuso para colunas TIMESTAMP. Não alterar instante, preencher eventos ausentes ou converter o histórico em tempo real.

- `order_approved_at < order_purchase_timestamp`: nenhum caso observado. Continua sendo uma regra para dados futuros.
- `order_delivered_carrier_date < order_approved_at`: 1.359 casos; `invalid_temporal_sequence` com `warning`, identificando coluna e coluna relacionada sem incluir valores.
- `order_delivered_customer_date < order_delivered_carrier_date`: 23 casos; mesma política de warning e preservação.
- Entrega posterior à estimativa: 7.827 casos. Isto é atraso operacional histórico, não erro de conversão nem warning de qualidade; calcular/relatar como métrica operacional.
- Ausências por status seguem a tabela acima. Em especial, `created`, `canceled`, `unavailable` e estágios anteriores à expedição podem ter eventos posteriores vazios; o status `delivered` com evento ausente é suspeito.
- `order_estimated_delivery_date` contém meia-noite em todos os valores observados, mas a decisão aprovada mantém `TIMESTAMP WITHOUT TIME ZONE`. Validar o timestamp completo e preservar a hora; nunca reduzir a DATE nem descartar horário.
- 42 coordenadas (31 fora da faixa aproximada de latitude e 37 fora da faixa aproximada de longitude; 26 aparecem nos dois conjuntos) estão fora do retângulo amplo de referência do Brasil `[-34,6] × [-74,-34]`. Como a caixa é aproximada, classificar inicialmente como aviso para revisão; não corrigir nem rejeitar coordenadas com base somente nesse teste.

Para a sequência, confirmar ordenação somente quando ambos os timestamps existirem e forem válidos. Valores NULL legítimos não produzem erro cronológico.

## 9. Integridade referencial e cardinalidade

“Obrigatória” abaixo descreve o vínculo da linha filha ao pai; não implica que todo pai precise ter uma linha filha.

| Relação | Regra de referência | Ausência/cardinalidade e política |
|---|---|---|
| Customers → Orders | `orders.customer_id` obrigatório para cada pedido. | Sem órfãos na auditoria; customer sem pedidos não é erro. |
| Orders → Order Items | `order_items.order_id` obrigatório; também `product_id` e `seller_id` obrigatórios para item. | 775 pedidos sem item; a maioria `unavailable`/`canceled`, oito em outros status. Não descartar; regra de completude/status pendente. |
| Orders → Payments | `order_payments.order_id` obrigatório para cada linha de pagamento. | Pedido sem pagamento pode ocorrer; um `delivered` sem pagamento merece revisão, mas não é órfão. |
| Orders → Reviews | `order_reviews.order_id` obrigatório para cada avaliação. | Avaliação é opcional por pedido; 768 pedidos sem review não são erro. Mais de uma linha por pedido é permitida pela origem. |
| Products → Order Items | `order_items.product_id` obrigatório para cada item. | Sem órfãos observados; produto sem venda não é erro. |
| Sellers → Order Items | `order_items.seller_id` obrigatório para cada item. | Sem órfãos observados; seller sem venda não é erro. |
| Products → Category Translation | Categoria de produto é opcional; tradução pode não existir. | 610 produtos sem categoria e 13 em duas categorias sem tradução. Manter categoria não traduzida; futura CURATED deve fazer união das categorias e LEFT JOIN para tradução. |

Validação futura deve usar igualdade de strings após validação de campo, sem transformar vazio em outro identificador. Uma referência encontrada em RAW mas inválida na STAGING não deve desaparecer: registrar o estado e distinguir “pai ausente da origem” de “pai presente porém inválido”.

## 10. Rastreabilidade e compatibilidade com DDL

- Cada uma das nove tabelas RAW tem PK `(source_file_id, source_row_number)`; `source_file_id` referencia `raw.source_file`. O importador conta registro CSV lógico, cabeçalho excluído.
- Cada tabela STAGING tem a mesma PK composta e FK composta à tabela RAW correspondente. Os campos são `BIGINT NOT NULL`; isso suporta uma linha de STAGING por linha RAW, inclusive inválidas. Não deduplicar ou pular linhas.
- CURATED relaciona as entidades promovidas à origem STAGING com os mesmos campos. `curated.geolocation` também conserva a proveniência por linha; nenhuma chave por CEP.
- A chave de revisão CURATED `(review_id, order_id)` não apresenta repetição no RAW; embora `review_id` sozinho repita em 789 grupos e `order_id` em 547, o par é único no perfil observado. Não implica unicidade de `review_id` isolado.
- Os seis campos CEP/UF seguem TEXT em STAGING e `VARCHAR(5)`/`VARCHAR(2)` em CURATED, como aprovado. A validação ocorre sem truncar.

### Divergências entre decisão aprovada e DDL atual

1. **Precisão de NUMERIC:** a decisão aprova `NUMERIC(23,20)` para coordenadas e `NUMERIC(12,2)` para valores monetários, mas `003_staging_tables.sql` declara esses cinco campos apenas como `NUMERIC`, sem precisão/escala. O arquivo não foi alterado nesta missão. Até uma eventual alteração aprovada do DDL, o pipeline terá de validar precisão e escala antes de inserir; o tipo atual do PostgreSQL não aplicará esses limites sozinho.
2. **Data estimada:** STAGING e `curated.orders` definem `order_estimated_delivery_date` como `TIMESTAMP WITHOUT TIME ZONE`, agora confirmado pela decisão. Sem divergência de tipo e sem alteração necessária.
3. **Demais tipos:** texto, inteiros, SMALLINT, TIMESTAMP sem fuso, CEP/UF TEXT e campos de validação são compatíveis com a matriz. RAW mantém as 52 colunas com nomes originais e `TEXT NOT NULL`.

Não há alteração estrutural realizada. A divergência de precisão/escala fica registrada para planejamento de implementação; não deve ser ocultada por um cast PostgreSQL que arredonde.

## 11. Decisões aprovadas na Missão 017-B

| Decisão | Regra consolidada | Justificativa/efeito |
|---|---|---|
| Precisão numérica | Coordenadas `NUMERIC(23,20)`; valores monetários `NUMERIC(12,2)`. Converter com decimal exato, sem float e sem arredondamento; excesso de precisão/escala é erro. | Preserva a escala observada e torna limites explícitos. RAW permanece a fonte textual original. |
| Estimativa de entrega | Manter `TIMESTAMP WITHOUT TIME ZONE` em STAGING e CURATED; validar e preservar o timestamp completo, inclusive hora. | Evita descartar componentes horários por conversão semântica para DATE e coincide com o DDL atual. |
| Sequência temporal | Envio anterior à aprovação (1.359) e entrega anterior ao envio (23) recebem `warning` se cada timestamp for válido. Preservar os valores sem correção ou inferência. | A sequência é suspeita, mas não torna inválidos os timestamps individualmente parseáveis. |
| Atraso na entrega | As 7.827 entregas posteriores à previsão são métrica operacional, não erro de conversão nem warning de qualidade. | Atraso é resultado do processo de entrega, não falha de formato. |
| Geografia | `outside_expected_geography` é warning exploratório. A caixa brasileira aproximada não rejeita coordenadas; valores dentro dos limites globais continuam tipados. | Evita invalidar automaticamente pontos por uma região aproximada. |
| Promoção | `valid` é elegível conforme regras de negócio; `warning` depende de política específica por código; `invalid` não é elegível à promoção automática. | Não deixa um warning bloquear o laboratório inteiro e não libera todos os warnings indiscriminadamente. |
| Robustez | Exigir uma linha STAGING por linha RAW, rastreabilidade, erros acumulados, lotes/transações, retomada idempotente e reconciliação; isolar erro de dado de falhas técnicas/infraestrutura. | Falha localizada não deve apagar origem nem transformar um lote inteiro em inválido. |

## 12. Políticas específicas de warning para CURATED

Não existe regra genérica de promoção para `warning`. A política é consultada pelo código do aviso. Um código novo, sem política definida, mantém somente as linhas afetadas fora da promoção automática e não interrompe as demais linhas/arquivos.

| Código de warning | Política de promoção | Tratamento downstream |
|---|---|---|
| `invalid_temporal_sequence` | **Permitida** para `curated.orders` quando os timestamps envolvidos foram individualmente parseados e as demais regras/refs do pedido são válidas. Promover os timestamps originais, sem alterar o sinal da sequência. | A linhagem CURATED permite consultar STAGING pelo par de origem. Métricas de duração/ordenação devem excluir ou segmentar pedidos com esse warning; não calcular duração negativa como duração operacional normal. |
| `outside_expected_geography` | **Permitida** para `curated.geolocation` se latitude/longitude forem conversões válidas dentro dos limites globais. | Preservar as coordenadas tipadas. Análises específicas do Brasil podem excluir/segmentar o warning; não corrigir ou rejeitar o ponto pela caixa aproximada. |
| `missing_optional_reference` | **Permitida somente** quando a relação é aprovada como opcional e o campo de destino CURATED aceita NULL sem violar FK. Caso contrário, manter a linha afetada em STAGING e reportar o motivo; continuar as demais promoções. | Categoria sem tradução não gera esse warning: a categoria deve ser mantida com tradução opcional/NULL segundo o modelo aprovado. |
| Qualquer código de warning não listado | **Não promover automaticamente** até haver política específica aprovada. | Isolar as linhas afetadas, registrar contagem e prosseguir com registros elegíveis dos demais códigos/arquivos. |

Esta política não altera o DDL CURATED nem adiciona coluna de warning a CURATED. A origem e `validation_errors` de STAGING continuam alcançáveis pelos campos de linhagem já existentes.

## 13. Robustez e retomada do futuro laboratório

Requisitos de implementação consolidados:

1. **Uma linha por origem:** cada chave `(source_file_id, source_row_number)` RAW deve resultar em exatamente uma linha STAGING, seja `valid`, `warning` ou `invalid`. Nenhuma linha inválida é descartada.
2. **Erros por registro:** validar conversões em Python antes de inserir; capturar falhas esperadas de valor por coluna, acumular vários erros sanitizados e continuar para a próxima linha. Não usar exceções técnicas como se fossem erro de dados.
3. **Lotes e transações:** processar em lotes configuráveis, cada um com fronteira transacional. Um erro técnico no lote reverte esse lote; lotes anteriores confirmados permanecem auditáveis e retomáveis.
4. **Idempotência:** a PK/FK composta de STAGING impede a duplicação da mesma origem. Na retomada, conferir as linhas existentes com a origem e a versão da transformação; linhas idênticas podem ser reconciliadas como já processadas. Conflito de conteúdo não deve ser ignorado com `ON CONFLICT DO NOTHING`: interromper a unidade afetada para investigação.
5. **Retomada segura:** após interrupção, reconectar e verificar banco, esquema, checksum da origem, versão/revisão do contrato e estado já persistido antes de retomar. Em falha com resultado de commit incerto, consultar e reconciliar a chave do lote antes de reenviar.
6. **Reconciliação:** por arquivo, `linhas RAW = valid + warning + invalid` e `linhas STAGING = linhas RAW`; contar também número de erros, não apenas linhas inválidas. Divergência bloqueia conclusão daquele arquivo e precisa de diagnóstico.
7. **Classes de falha:**
   - *Falha de dados*: conversão/domínio esperado; NULL tipado quando aplicável, erro rastreável, estado de linha apropriado e processamento continua.
   - *Falha técnica*: bug, incompatibilidade de schema ou constraint inesperada; reverter lote, registrar falha técnica e não rotular linhas em massa como `invalid`.
   - *Falha de infraestrutura*: indisponibilidade/perda de conexão; não tratar como erro de dados. Retomar somente após reconectar e reconciliar commit/checkpoint.
8. **Segredos e privacidade:** mensagens de erro usam códigos/campos, não valores rejeitados, comentários, dados pessoais ou credenciais.

### Lacuna do DDL para auditoria de transformação

O DDL atual fornece chave de origem, `validation_status`, `validation_errors` e `validated_at`, suficientes para localizar/contar linhas STAGING. Ele não registra `transform_run_id`, versão de código/contrato, checksum por execução, checkpoint de lote ou histórico de tentativas. Assim, a PK permite uma retomada idempotente por reconciliação, mas não fornece sozinha uma trilha operacional completa da execução. A implementação deverá propor em missão própria uma tabela de controle/auditoria ou alternativa equivalente antes de afirmar rastreabilidade de lotes e versões. Nenhum DDL foi proposto ou alterado nesta missão.

## 14. Pontos ainda pendentes para implementação

As decisões da Missão 017-B acima estão resolvidas. Antes de implementar, ainda precisam ser fechados:

1. Como aplicar fisicamente os typmods numéricos aprovados: futura migração DDL autorizada ou validação estrita em Python mantendo o DDL atual sem limites. Até essa decisão, a validação pré-cast em Python é necessária para cumprir a regra sem arredondamento.
2. Aprovação da política de ausência de datas por `order_status`, especialmente os 14/2/8 casos vazios em `delivered`; as contagens são conhecidas, mas sua semântica individual ainda não foi aprovada.
3. Aprovação final dos domínios de validação (UF/CEP, enums, faixa global de coordenadas, score e valores não negativos) e de quais falhas de domínio guardam NULL ou valor convertido em STAGING. A caixa geográfica aproximada permanece exclusivamente warning.
4. Desenho e retenção da auditoria/checkpoint de transformações, incluindo versão do código/contrato e política de reconciliação após resultado de commit incerto.
5. Se não houver política explícita para um código futuro de warning, ele permanece em STAGING e somente as linhas afetadas não são promovidas; o restante do laboratório prossegue.

## 15. Recomendação para implementação posterior

Após aprovação dos pontos pendentes, implementar em missão separada um transformador determinístico RAW→STAGING que leia em lotes, não altere RAW, aplique as precisões sem arredondar, preserve uma linha por origem, acumule erros por registro, use transações/checkpoints reconciliáveis e aplique a matriz de promoção por código de warning. Os testes devem cobrir reexecução, interrupção, falha parcial e classificação de falhas de dados/técnicas/infraestrutura sem tocar em registros pessoais de teste.

## 16. Arquivos e execução da Missão 017-B

- Atualizado somente: `docs/data-quality/mission-017-staging-data-contract.md`.
- Nenhum SQL foi executado. Nenhuma tabela, dado, configuração, código de importação ou serviço foi alterado nesta Missão 017-B.
- Nenhuma consulta ao banco, transformação ou comando Docker foi executado nesta atualização documental.
- Nenhuma dependência foi instalada; sem staging, commit ou push.

## 17. Decisão adicional aprovada na Missão 025

A ausência inesperada de cada um dos três timestamps em um pedido `delivered` recebe `warning` com código `unexpected_missing_delivered_timestamp`. O campo tipado permanece SQL NULL, a RAW permanece intacta, e cada campo ausente gera uma ocorrência separada. Uma linha com duas ausências gera duas ocorrências em `validation_errors`, mas somente uma linha STAGING. A política de promoção aprovada permite considerar esses pedidos para `curated.orders` se as demais regras de negócio e referências forem satisfeitas.

Esta decisão substitui a pendência anterior somente para os três campos e para o status `delivered`. Ela não aprova domínios de UF, formato exato de CEP, enums, sinais/faixas de números, ordinais, nota de avaliação ou referências entre tabelas.
