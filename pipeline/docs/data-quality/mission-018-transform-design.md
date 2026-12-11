# Missão 018 — Desenho Técnico RAW → STAGING

**Estado:** desenho proposto para revisão; nenhuma transformação foi implementada.  
**Objetivo operacional futuro:** produzir uma linha tipada por cada linha RAW, com validação, auditoria, idempotência e retomada segura.

## 1. Resumo executivo

O pipeline recomendado lê as nove tabelas RAW em ordem de `source_row_number`, converte e valida cada registro em Python e grava cada lote em uma transação PostgreSQL. Cada linha, inclusive inválida, deve ser inserida na tabela STAGING correspondente com a mesma chave de proveniência. Erros de dados ficam na linha; falhas técnicas ou de infraestrutura revertem o lote sem classificar indiscriminadamente registros como inválidos.

O checkpoint de cada lote e as linhas STAGING devem ser confirmados na **mesma transação**. Isso resolve a incerteza de uma conexão perdida durante `COMMIT`: após reconectar, o estado `committed` e as linhas existem juntos ou nenhum dos dois existe. A chave de versão do trabalho impede executar regras diferentes sobre linhas STAGING já ocupadas.

Recomendações principais:

- Aplicar ausência temporal por status conforme a matriz real abaixo. Nos 14/2/8 casos `delivered` sem evento, recomendar `warning` e NULL no timestamp tipado, sem inventar valor; a promoção do warning é uma decisão a aprovar.
- Controlar a transformação em `staging.transform_run`, `staging.transform_file_run` e `staging.transform_batch` (DDL ilustrativo, não executado).
- Converter `NUMERIC` somente após validação com `Decimal`, comprovando que o valor cabe na precisão/escala sem arredondar.
- Não criar FKs de negócio nas tabelas STAGING: elas poderiam rejeitar linhas inválidas e violar a regra de uma linha STAGING por linha RAW. Validar referências como regra da aplicação e manter o erro rastreável.
- `valid` é elegível à promoção conforme regras de negócio; `warning` somente com política por código; `invalid` não é promovido automaticamente.

## 2. Fontes e estruturas analisadas

Foram consultados `AGENTS.md`, `database/README.md`, o contrato da Missão 017-B, o relatório da Missão 016, os SQLs `001` a `005`, `src/ingestion/` e a auditoria RAW atual. **Não existe `README.md` na raiz**; essa referência do escopo foi verificada e não encontrada.

Fatos relevantes do DDL:

- `raw.import_run`, `raw.source_file` e `raw.import_file_run` guardam execução RAW, SHA-256, contagens e status. A inspeção read-only encontrou `run_id=1`, status `succeeded`, 9 arquivos e 1.550.922 registros de origem/carregados.
- As nove tabelas RAW preservam as colunas originais como `TEXT NOT NULL`; PK `(source_file_id, source_row_number)` identifica cada registro lógico.
- Cada tabela STAGING tem essa mesma PK composta e uma FK composta para a respectiva linha RAW, além de `validation_status`, `validation_errors` e `validated_at`.
- O DDL STAGING **não** tem FKs para as chaves de negócio (pedido, cliente, produto, vendedor ou categoria). Essa ausência é compatível com a preservação de linhas com referência inválida.
- STAGING declara coordenadas e valores monetários como `NUMERIC` sem precisão/escala; a aplicação precisa impor as regras aprovadas `NUMERIC(23,20)` e `NUMERIC(12,2)` antes de gravar, até existir migração aprovada.
- CURATED contém FKs de negócio. Os três timestamps de ciclo de vida do pedido são nullable em `curated.orders`; `order_estimated_delivery_date` é `TIMESTAMP WITHOUT TIME ZONE` e obrigatório.
- `005_indexes.sql` cria índices para CURATED; não cria índices nem auditoria/checkpoints para a transformação STAGING.
- O importador RAW atual não transforma dados para STAGING. Ele não será alterado nesta missão.

## 3. Contagens reais de ausência temporal por status

Consultado em `olist_db` com `transaction_read_only=on`. Para cada campo, `preenchidos = total − vazios`. A tabela reproduz os números retornados pelo PostgreSQL, sem inferência ou amostragem.

| `order_status` | Campo temporal | Total | Vazios | Preenchidos | Classificação recomendada para ausência |
|---|---|---:|---:|---:|---|
| `approved` | `order_approved_at` | 2 | 0 | 2 | `unexpected_missing` se vier a ocorrer |
| `approved` | `order_delivered_carrier_date` | 2 | 2 | 0 | `expected_missing` |
| `approved` | `order_delivered_customer_date` | 2 | 2 | 0 | `expected_missing` |
| `canceled` | `order_approved_at` | 625 | 141 | 484 | `expected_missing` |
| `canceled` | `order_delivered_carrier_date` | 625 | 550 | 75 | `expected_missing` |
| `canceled` | `order_delivered_customer_date` | 625 | 619 | 6 | `expected_missing` |
| `created` | `order_approved_at` | 5 | 5 | 0 | `not_applicable` |
| `created` | `order_delivered_carrier_date` | 5 | 5 | 0 | `not_applicable` |
| `created` | `order_delivered_customer_date` | 5 | 5 | 0 | `not_applicable` |
| `delivered` | `order_approved_at` | 96.478 | 14 | 96.464 | `unexpected_missing` |
| `delivered` | `order_delivered_carrier_date` | 96.478 | 2 | 96.476 | `unexpected_missing` |
| `delivered` | `order_delivered_customer_date` | 96.478 | 8 | 96.470 | `unexpected_missing` |
| `invoiced` | `order_approved_at` | 314 | 0 | 314 | `unexpected_missing` se vier a ocorrer |
| `invoiced` | `order_delivered_carrier_date` | 314 | 314 | 0 | `expected_missing` |
| `invoiced` | `order_delivered_customer_date` | 314 | 314 | 0 | `expected_missing` |
| `processing` | `order_approved_at` | 301 | 0 | 301 | `unexpected_missing` se vier a ocorrer |
| `processing` | `order_delivered_carrier_date` | 301 | 301 | 0 | `expected_missing` |
| `processing` | `order_delivered_customer_date` | 301 | 301 | 0 | `expected_missing` |
| `shipped` | `order_approved_at` | 1.107 | 0 | 1.107 | `unexpected_missing` se vier a ocorrer |
| `shipped` | `order_delivered_carrier_date` | 1.107 | 0 | 1.107 | `unexpected_missing` se vier a ocorrer |
| `shipped` | `order_delivered_customer_date` | 1.107 | 1.107 | 0 | `expected_missing` |
| `unavailable` | `order_approved_at` | 609 | 0 | 609 | `unexpected_missing` se vier a ocorrer |
| `unavailable` | `order_delivered_carrier_date` | 609 | 609 | 0 | `not_applicable` |
| `unavailable` | `order_delivered_customer_date` | 609 | 609 | 0 | `not_applicable` |
| **Total** | **`order_approved_at`** | **99.441** | **160** | **99.281** |  |
| **Total** | **`order_delivered_carrier_date`** | **99.441** | **1.783** | **97.658** |  |
| **Total** | **`order_delivered_customer_date`** | **99.441** | **2.965** | **96.476** |  |

Nos pedidos `canceled`, consulta adicional confirmou que os 141 sem aprovação também não têm data de transportadora nem de entrega, e os 550 sem data de transportadora também não têm entrega. Isso dá suporte a `expected_missing` nesse status, sem afirmar que toda ausência futura será legítima. A regra é por status e pelos eventos que ocorreram; timestamps preenchidos devem ser mantidos mesmo em pedido cancelado.

### Política temporal recomendada

- `expected_missing` e `not_applicable`: converter `''` em SQL `NULL`, sem erro; manter o pedido e contar a ausência para reconciliação/qualidade. A linha continua `valid` se não houver outra validação que a altere.
- `unexpected_missing`: converter `''` em SQL `NULL`, registrar `unexpected_missing_value` com coluna e código, e classificar como `warning` (não `invalid`). O campo de destino admite NULL em CURATED. Recomendo permitir promoção do pedido com os timestamps ausentes preservados como NULL e warning consultável por linhagem; métricas que dependam do evento devem tratar NULL explicitamente. **Essa política para os 14/2/8 casos é recomendação para aprovação**, pois a Missão 017-B não definiu sua promoção.
- `pending_review`: para um status novo, não inferir se o evento vazio era esperado. O status desconhecido também recebe `invalid_enum`, portanto a linha fica `invalid` e não é promovida automaticamente; preservar a string de status e o timestamp ausente como NULL com rastreabilidade.
- Valor temporal não vazio inválido: coluna TIMESTAMP NULL, erro `invalid_timestamp`, estado `invalid`; linha permanece em STAGING.
- Sequência inversa com timestamps válidos: `invalid_temporal_sequence`/`warning`, valores originais tipados preservados. Missão 016 observou 1.359 envios anteriores à aprovação e 23 entregas anteriores ao envio.
- Entrega posterior à previsão (7.827 observadas) é métrica operacional, sem erro ou warning de conversão.
- `order_estimated_delivery_date` permanece timestamp completo, sem truncar a hora.

## 4. Arquitetura do laboratório e auditoria proposta

### Fluxo

1. Adquirir um lock advisory por execução/versão para evitar dois transformadores concorrentes sobre as mesmas linhas.
2. Verificar o RAW: execução importadora `succeeded`, checksum de arquivo, `source_file_id`, contagem e mapeamento arquivo→tabela. O input vem de RAW; ZIP não é reimportado.
3. Criar ou localizar a execução lógica pela combinação de `raw_import_run_id`, checksum do contrato e versão do código. Uma versão divergente não substitui linhas STAGING.
4. Para cada tabela RAW, ler por ordem de `source_row_number`, em cursor/batches limitados. Validar todos os campos em Python antes do INSERT.
5. Em cada transação, inserir as linhas tipadas, erros e estados, atualizar contagens de arquivo e marcar o lote `committed`. Esses passos são atômicos.
6. Fechar arquivo/execução com contagens reconciliadas. `succeeded` requer cobertura completa; `partial`/`failed` mantém status e erro técnico sem apagar lotes confirmados.

### `staging.transform_run`

Uma linha representa a execução lógica de uma transformação para um RAW importado e uma combinação imutável de contrato/código. Deve responder banco/origem, checksum do ZIP, contrato e código, início/fim, número de tentativas, status e totais `valid`/`warning`/`invalid`.

### `staging.transform_file_run`

Uma linha por fonte no run: `source_file_id`, nome, SHA-256, tabela-alvo, contagem esperada/processada, estados, tentativas, status, timestamps e último código técnico de erro. A aplicação valida que a fonte está associada ao `raw.import_run_id` por `raw.import_file_run` e que checksum/contagem batem.

### `staging.transform_batch`

Uma linha por faixa estável de `source_row_number`: número do lote, início/fim inclusivos, contagem esperada/processada, `valid`/`warning`/`invalid`, tentativas, status e erro técnico. Faixas não se sobrepõem, são contíguas e cobrem todo o arquivo. Índices propostos: `(run_status, started_at)` em run; `(transform_run_id, file_status)` em file; `(transform_run_id, source_file_id, batch_status)` em batch. As PKs já cobrem busca pela chave do run/arquivo/lote.

## 5. Recuperação por cenário

| Cenário | Ação de recuperação | Garantia / condição de parada |
|---|---|---|
| Falha antes do primeiro lote | Manter execução `running`, nenhum lote confirmado. Revalidar versão/origem e começar no primeiro lote. | Sem linhas de dados gravadas. |
| Falha durante leitura RAW | Reverter a transação corrente; lotes anteriores continuam `committed`. Retomar pela primeira faixa pendente após revalidar checksum e contagens. | Erro de leitura técnico; não rotular linhas da faixa como `invalid`. |
| Falha de conversão de um registro | Converter apenas a coluna inválida em NULL quando aplicável, agregar todos os erros sanitizados, inserir a linha como `invalid` e seguir. | Erros de dado conhecidos são isolados por linha; valor de RAW permanece. |
| Exceção inesperada durante transformação | Reverter lote atual e classificar como falha técnica; não converter exceção de programação em erro de dado. | Corrigir código/versionar antes de retomar; não confirmar lote parcial. |
| Falha durante gravação do lote | PostgreSQL reverte a transação incluindo linhas e checkpoint; registrar falha do lote em transação separada se a conexão permitir. | Se não conseguir registrar, estado anterior permanece `pending`/`running` e é reconciliado depois. |
| Conexão perdida durante `COMMIT` | Reconectar; consultar estado do lote e contagem/faixa na tabela STAGING. Se checkpoint `committed` e todas as linhas correspondem, não reenviar. Se checkpoint e linhas ausentes, repetir. Se misto/divergente, parar para investigação. | Nunca reenviar às cegas; dados e checkpoint confirmam juntos ou revertem juntos. |
| Processo encerrado após vários lotes | Verificar execução, versão, fontes e todos os lotes; retomar somente faixas `pending`/`failed` reconciliadas. | Não recarregar lote `committed`; comparar contagens e limites de linha. |
| Mesmo ZIP, contrato e código | Se execução concluída, validar audit/run e linhas tipadas por checksum/contagem e determinismo; retornar no-op. Se parcial, retomar. | PK composta impede duplicação; conflito de conteúdo não é ignorado. |
| Versão de contrato/código diferente | Recusar processamento se o mesmo `source_file_id` já tem linhas STAGING de outra versão. | Não sobrescrever. Usar futura tabela/schema versionado ou procedimento de rebuild explicitamente aprovado. |

**Regra crítica de checkpoint:** alterar `batch_status` para `committed` dentro da mesma transação que insere as linhas. Nunca confirmar o checkpoint antes do `COMMIT` dos dados. Ao retomar, confirmar `rows in batch = source_row_end - source_row_start + 1` e `processed = valid + warning + invalid`, além do status da auditoria.

## 6. Idempotência, versionamento e reprocessamento

- Identidade da transformação: `raw_import_run_id` + checksum/versão do contrato + versão/revisão do código. A mesma combinação significa as mesmas regras determinísticas.
- A PK STAGING `(source_file_id, source_row_number)` continua sendo a barreira final de duplicação.
- Reexecução igual: localizar a execução, verificar arquivo/checksum, lotes e linhas STAGING; retornar no-op se íntegra ou retomar se parcial. Não usar `ON CONFLICT DO NOTHING` como reconciliação.
- `attempt_count` aumenta ao retomar. A execução concluída da mesma versão não reescreve os dados.
- Contrato ou código diferente: não atualizar as linhas STAGING existentes. Interromper antes da escrita e apontar versão já registrada. Uma correção de regra deve ganhar nova versão; para dados já tipados, criar alvo versionado ou realizar rebuild por processo futuro autorizado.
- Reprocessamento de um arquivo: permitido apenas com a mesma versão, checksum e mapeamento e após conferir seus lotes. Se as linhas correspondem, no-op. Se faltam linhas sem checkpoint confirmado, retomar faixas. Se há linhas sem batch auditável ou divergência, parar; não apagar arquivo nem substituir dados.
- Mudar só a versão do código também é mudança de transformação. Não assumir que a saída permanece idêntica sem reconciliação.
- No desenho proposto, `transform_run` é a execução lógica e guarda contador de tentativas; não preserva o detalhe de cada tentativa. Se auditoria histórica de cada retry for obrigatória, adicionar futuramente tabela de tentativas, fora do escopo desta missão.

## 7. Conversão numérica exata

Usar `Decimal` diretamente do texto RAW, nunca `float`. Validar lexicalmente decimal com sinal opcional, dígitos/ponto e, se aprovado, expoente `e/E`; rejeitar vírgula de milhar, `NaN`, `Infinity` e string vazia como decimal. A string RAW nunca é modificada.

Para cada alvo `NUMERIC(p,s)`, antes do INSERT:

1. Construir `Decimal(texto)` e confirmar que é finito.
2. Determinar escala efetiva após remover apenas zeros finais que não alteram o valor matemático. Ex.: `12.3400` tem valor exatamente representável com escala 2.
3. Rejeitar se houver dígito não zero além da escala permitida ou se os dígitos inteiros excederem `p-s`.
4. Aplicar limites de domínio separados (p.ex. coordenada global e não negatividade monetária); não confundir range com precisão.
5. Passar o `Decimal` validado ao Psycopg. Não depender do cast de `NUMERIC(p,s)`, pois PostgreSQL pode arredondar escala excedente antes de verificar overflow.

Exemplos:

| Campo/tipo | Texto | Resultado | Motivo |
|---|---|---|---|
| Monetário `NUMERIC(12,2)` | `9999999999.99` | Aceito no limite | 10 dígitos inteiros e 2 decimais. |
| Monetário | `10000000000.00` | Rejeitado | Overflow: 11 dígitos inteiros; `invalid_numeric`. |
| Monetário | `12.345` | Rejeitado | Dígito não zero além de duas casas; nunca arredondar. |
| Monetário | `12.3400` | Aceito | Zeros finais são matematicamente removíveis sem alterar valor. |
| Coordenada `NUMERIC(23,20)` | `-23.55052000000000000000` | Aceito se dentro da faixa global | Negativo é válido; escala representável. |
| Coordenada | `123.123456789012345678901` | Rejeitado | Escala efetiva de 21 casas. |
| Coordenada | `1234.0` | Rejeitado | Excede 3 dígitos inteiros da precisão. |
| Coordenada | `181.0` longitude | Conversível, mas `invalid_range` | Cabe no NUMERIC; excede faixa global de longitude. |
| NUMERIC | `1.23E+2` | Aceito se parser científico for aprovado | `Decimal` exato; não passar por float. |
| NUMERIC | `1,23` ou `NULL` literal | Rejeitado como decimal | `invalid_numeric`; RAW continua com o texto exato. |
| Campo numérico opcional | `''` | SQL NULL sem erro | Somente para colunas opcionais explicitamente aprovadas. |

## 8. Validação, erros e promoção

### Falha de dado versus falha técnica

- **Erro de dado:** valor fora do tipo/faixa/domínio, timestamp inválido ou referência de negócio ausente. Registrar código e coluna sem conteúdo rejeitado; salvar linha STAGING. Estado `invalid` para falha que impede uso tipado; `warning` para exceção preservada com política explícita.
- **Warning de negócio:** cronologia inversa, coordenada fora da região aproximada, ausência condicional suspeita. Não corrige valor e não impede todo o lote. Promoção é por código.
- **Falha técnica:** bug, schema incompatível, constraint inesperada ou falha do driver; rollback do lote e execução/file status apropriado. Não contar como erro de dados.
- **Falha de infraestrutura:** conexão perdida/indisponibilidade; preservar lotes confirmados, verificar estado no banco antes de retomar e nunca inferir sucesso apenas pela falta de resposta.

### Preservar uma linha mesmo sem referência de negócio

O DDL STAGING tem FK apenas para a linha RAW de origem, não para as chaves de negócio. Recomenda-se manter essa estrutura: `customer_id`, `order_id`, `product_id` ou `seller_id` ausente/inexistente recebe erro `missing_required_reference`/`invalid`, mas não impede a inserção da linha STAGING. Campo vazio conserva a regra de tipo/texto do contrato; referência não encontrada com valor presente mantém a string original tipada em TEXT. A validação usa lookup e registra coluna/código; não cria FK obrigatória em STAGING.

Referências opcionais (categoria/tradução) permanecem NULL ou sem tradução conforme contrato. Categoria sem tradução deve seguir para `curated.product_categories` com tradução opcional, sem inventar nome.

### Política recomendada por status

- `valid`: elegível à CURATED, respeitando integridade de negócio e ordem de carga.
- `warning/invalid_temporal_sequence`: promoção permitida a `curated.orders` se timestamps individuais são válidos; manter valores. Consultas de duração devem excluir/segmentar ordens com warning via linhagem STAGING.
- `warning/outside_expected_geography`: promoção permitida a `curated.geolocation` quando dentro dos limites globais. A caixa brasileira é somente exploratória.
- `warning/unexpected_missing_value` nos 14/2/8 eventos `delivered`: recomendar promoção de `curated.orders`, pois os destinos temporais são nullable; os valores permanecem NULL e métricas daquele evento devem contabilizar ausência. **Requer aprovação humana.**
- `warning/missing_optional_reference`: promoção somente se o vínculo for realmente opcional e o destino aceitar NULL.
- Warning sem política conhecida: não promover somente a linha afetada; continuar o restante do laboratório.
- `invalid`: não promover automaticamente. Não eliminar da STAGING.
- Atraso em relação à previsão é métrica, não warning de transformação.

## 9. Testes obrigatórios antes da implementação

Os testes abaixo são especificação, não foram implementados ou executados nesta missão.

| Cenário | Resultado esperado | Risco protegido |
|---|---|---|
| Cada um dos 8 status × 3 campos temporais, usando a tabela real | Classificação e contagem iguais à política; nenhum NULL inferido como data | Regra temporal incompleta/estatísticas inventadas |
| `approved`, `invoiced`, `processing`, `shipped` ou `unavailable` sem aprovação | `unexpected_missing_value` conforme matriz | Ausência crítica ocultada |
| `created` sem três eventos | NULL/not_applicable sem warning | Erro falso para etapa ainda não ocorrida |
| `canceled` sem eventos posteriores | NULL esperado sem erro | Penalizar cancelamento pré-fulfillment |
| `delivered` sem aprovação (14), carrier (2) ou entrega (8) | NULL + warning com coluna/código; não descartar | Perda silenciosa de evento faltante |
| Status temporal desconhecido | pending review/sem promoção automática | Aplicar regra inventada a novo estado |
| Timestamp vazio permitido | SQL NULL sem erro | NULLIF global indevido |
| Timestamp vazio inesperado | NULL + código esperado, warning conforme política | NULL silencioso |
| Timestamp inválido não vazio | NULL tipado, `invalid_timestamp`, linha inserida | Abortamento de lote por uma célula |
| Envio antes da aprovação e entrega antes do envio | warning; timestamps idênticos à origem | “Corrigir” data e apagar sinal de anomalia |
| Entrega após previsão | métrica operacional, sem erro | Atraso classificado como falha de conversão |
| Coordenada fora da caixa aproximada, dentro da faixa global | warning e valor numérico mantido; promoção conforme política | Rejeitar posição válida por retângulo aproximado |
| Coordenada fora da faixa global | `invalid_range`; valor RAW intacto | Geografia impossível usada como coordenada normal |
| Monetário no máximo `9999999999.99` | Decimal aceito | Limite `NUMERIC(12,2)` mal implementado |
| Monetário acima de 10 dígitos inteiros | `invalid_numeric`, sem insert arredondado | Overflow |
| Monetário `12.345` | Rejeitado sem round | Arredondamento silencioso |
| Monetário `12.3400` | Aceito como valor exato | Rejeição de zeros finais sem perda matemática |
| Coordenada negativa dentro da faixa global | Decimal aceito | Rejeitar sinal negativo válido |
| Coordenada acima da escala/precisão aprovada | `invalid_numeric`, RAW intacto | Cast SQL arredondar/truncar |
| Expoente `1.23E+2` | Aceito somente se a gramática aprovada o permitir, sem float | Divergência de parser científico |
| Vazio e texto inválido (`NULL`/`\N` em NUMERIC) | Regra de vazio por coluna; inválido recebe NULL + erro | Token textual tratado como NULL global |
| Decimal `NaN`, Infinity ou separador vírgula | Rejeitado | Valores não finitos/locale ambíguo |
| Linha válida | uma linha STAGING, status `valid`, sem erros | Linha fonte descartada |
| Warning permitido e warning desconhecido | permitido segue política; desconhecido fica só na STAGING | Promoção global de warnings |
| Registro invalid | inserido em STAGING, não vai automaticamente à CURATED | Descarte ou promoção inválida |
| Referência obrigatória vazia/ausente | linha fica STAGING `invalid`, sem FK de negócio rejeitá-la | Perda de rastreabilidade |
| Referência opcional ausente/categoria sem tradução | preservar categoria e política nullable; sem tradução inventada | Perda de categoria |
| Reexecução mesmo ZIP/contrato/código | no-op ou retoma faixas; contagens não duplicam | Duplicação por retry |
| Falha entre lotes | lotes committed intactos; próximos pendentes retomados | Recarregar dados confirmados |
| Falha na gravação antes do commit | lote inteiro revertido; checkpoint não committed | Checkpoint adiantado ou linha parcial |
| Conexão perdida durante commit | reconcilia batch e linhas após reconectar; não retry cego | Duplicar lote de commit ambíguo |
| Auditoria diz committed, mas contagem/faixa diverge | parar execução e reportar inconsistência | Declarar sucesso falso |
| Contrato/código diferente com STAGING preenchida | recusa sem sobrescrever | Misturar versões na mesma PK |
| Reconciliação completa | por arquivo RAW = STAGING = valid + warning + invalid | Omissão de linhas/status |
| Comentário/dado pessoal em linha inválida | erro/log contém só coluna/código | Exposição de cliente |
| Falha técnica ou de infraestrutura | classificação correta, rollback/reconexão; não vira invalid | Contaminar qualidade com indisponibilidade |

## 10. DDL proposto — somente referência, NÃO EXECUTAR

O exemplo é ilustrativo, não foi validado por execução nem substitui revisão de constraints. Ele supõe os schemas/objetos RAW existentes e serve para discussão em missão futura.

```sql
-- PROPOSTA DOCUMENTAL — NÃO EXECUTAR NESTA MISSÃO
CREATE TABLE staging.transform_run (
    transform_run_id       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    raw_import_run_id      BIGINT NOT NULL
                               REFERENCES raw.import_run (run_id) ON DELETE RESTRICT,
    archive_sha256         CHAR(64) NOT NULL
                               CHECK (archive_sha256 ~ '^[0-9a-f]{64}$'),
    contract_version      TEXT NOT NULL,
    contract_sha256       CHAR(64) NOT NULL
                               CHECK (contract_sha256 ~ '^[0-9a-f]{64}$'),
    code_version          TEXT NOT NULL,
    run_status            TEXT NOT NULL
                               CHECK (run_status IN ('running', 'succeeded', 'partial', 'failed')),
    attempt_count         INTEGER NOT NULL DEFAULT 1 CHECK (attempt_count > 0),
    expected_file_count   INTEGER NOT NULL CHECK (expected_file_count >= 0),
    source_record_count   BIGINT NOT NULL DEFAULT 0 CHECK (source_record_count >= 0),
    processed_count       BIGINT NOT NULL DEFAULT 0 CHECK (processed_count >= 0),
    valid_count           BIGINT NOT NULL DEFAULT 0 CHECK (valid_count >= 0),
    warning_count         BIGINT NOT NULL DEFAULT 0 CHECK (warning_count >= 0),
    invalid_count         BIGINT NOT NULL DEFAULT 0 CHECK (invalid_count >= 0),
    started_at            TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_attempt_at       TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at           TIMESTAMPTZ,
    failure_class         TEXT CHECK (failure_class IS NULL OR
                                failure_class IN ('technical', 'infrastructure', 'configuration')),
    error_code            TEXT,
    UNIQUE (raw_import_run_id, contract_sha256, code_version),
    CHECK (processed_count = valid_count + warning_count + invalid_count),
    CHECK (finished_at IS NULL OR finished_at >= started_at)
);

CREATE TABLE staging.transform_file_run (
    transform_run_id      BIGINT NOT NULL
                               REFERENCES staging.transform_run (transform_run_id) ON DELETE RESTRICT,
    source_file_id        BIGINT NOT NULL
                               REFERENCES raw.source_file (source_file_id) ON DELETE RESTRICT,
    source_file_name      TEXT NOT NULL,
    source_sha256         CHAR(64) NOT NULL
                               CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    target_table          TEXT NOT NULL,
    file_status           TEXT NOT NULL
                               CHECK (file_status IN ('pending', 'running', 'succeeded', 'partial', 'failed')),
    attempt_count         INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    expected_count        BIGINT NOT NULL CHECK (expected_count >= 0),
    processed_count       BIGINT NOT NULL DEFAULT 0 CHECK (processed_count >= 0),
    valid_count           BIGINT NOT NULL DEFAULT 0 CHECK (valid_count >= 0),
    warning_count         BIGINT NOT NULL DEFAULT 0 CHECK (warning_count >= 0),
    invalid_count         BIGINT NOT NULL DEFAULT 0 CHECK (invalid_count >= 0),
    started_at            TIMESTAMPTZ,
    finished_at           TIMESTAMPTZ,
    failure_class         TEXT CHECK (failure_class IS NULL OR
                                failure_class IN ('technical', 'infrastructure', 'configuration')),
    error_code            TEXT,
    PRIMARY KEY (transform_run_id, source_file_id),
    UNIQUE (transform_run_id, source_file_name),
    CHECK (processed_count = valid_count + warning_count + invalid_count),
    CHECK (finished_at IS NULL OR (started_at IS NOT NULL AND finished_at >= started_at))
);

CREATE TABLE staging.transform_batch (
    transform_run_id      BIGINT NOT NULL,
    source_file_id        BIGINT NOT NULL,
    batch_number          INTEGER NOT NULL CHECK (batch_number > 0),
    source_row_start      BIGINT NOT NULL CHECK (source_row_start > 0),
    source_row_end        BIGINT NOT NULL,
    batch_status          TEXT NOT NULL
                               CHECK (batch_status IN ('pending', 'running', 'committed', 'failed')),
    attempt_count         INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    source_count          BIGINT NOT NULL CHECK (source_count > 0),
    processed_count       BIGINT NOT NULL DEFAULT 0 CHECK (processed_count >= 0),
    valid_count           BIGINT NOT NULL DEFAULT 0 CHECK (valid_count >= 0),
    warning_count         BIGINT NOT NULL DEFAULT 0 CHECK (warning_count >= 0),
    invalid_count         BIGINT NOT NULL DEFAULT 0 CHECK (invalid_count >= 0),
    started_at            TIMESTAMPTZ,
    finished_at           TIMESTAMPTZ,
    failure_class         TEXT CHECK (failure_class IS NULL OR
                                failure_class IN ('technical', 'infrastructure', 'configuration')),
    error_code            TEXT,
    PRIMARY KEY (transform_run_id, source_file_id, batch_number),
    FOREIGN KEY (transform_run_id, source_file_id)
        REFERENCES staging.transform_file_run (transform_run_id, source_file_id) ON DELETE RESTRICT,
    UNIQUE (transform_run_id, source_file_id, source_row_start, source_row_end),
    CHECK (source_row_end >= source_row_start),
    CHECK (source_count = source_row_end - source_row_start + 1),
    CHECK (processed_count = valid_count + warning_count + invalid_count),
    CHECK (finished_at IS NULL OR (started_at IS NOT NULL AND finished_at >= started_at))
);

CREATE INDEX idx_transform_run_status_started
    ON staging.transform_run (run_status, started_at);
CREATE INDEX idx_transform_file_run_status
    ON staging.transform_file_run (transform_run_id, file_status);
CREATE INDEX idx_transform_batch_status
    ON staging.transform_batch (transform_run_id, source_file_id, batch_status);
```

Antes de qualquer implementação, revisar: política de retenção, estados permitidos, unicidade por versão, proteção de `error_code`, associação exata de `source_file_id` ao `raw.import_file_run` e se uma tabela adicional para histórico detalhado de tentativas é necessária. O DDL de exemplo não adiciona FK de negócio nas tabelas STAGING.

## 11. Decisões recomendadas e pendências

### Recomendadas

1. Adotar `expected_missing`/`not_applicable` sem erro e `unexpected_missing` como warning com NULL tipado.
2. Para os 14/2/8 eventos ausentes em `delivered`, permitir promoção warning a `curated.orders` porque os campos são nullable, mantendo a ausência e exigindo tratamento explícito em métricas. Submeter essa regra a aprovação.
3. Usar as três tabelas de auditoria propostas e confirmar checkpoint no mesmo commit que os dados.
4. Reutilizar a versão idêntica de forma no-op/reconciliada; recusar mudança de código/contrato se a mesma origem já ocupa a PK STAGING.
5. Não criar FKs de negócio em STAGING; validar lookup e registrar invalid, preservando a linha.
6. Enforçar limites numéricos no Python enquanto o DDL continuar sem typmods; uma migração futura pode adicionar os limites ao PostgreSQL após aprovação.

### Pendências para aprovação

- Aprovar a classificação/promoção de `unexpected_missing_value` para os 14/2/8 eventos `delivered`.
- Aprovar os nomes/estados/campos das tabelas de auditoria e se `transform_attempt` (histórico detalhado) é necessário além de contadores.
- Decidir entre manter validação numérica exclusivamente no código ou propor migração futura com typmods `NUMERIC(23,20)`/`NUMERIC(12,2)`.
- Aprovar gramática que aceita notação científica para Decimal. A recomendação neste desenho é aceitar expoente decimal finito, sem float.
- Definir tamanho de lote configurável com base em desempenho medido, não fixar um número neste desenho.
- Confirmar regra para status de pedido desconhecido e eventual evolução do domínio.

## 12. Checklist antes de implementar

- [ ] Aprovar matriz temporal e política de warning dos eventos `delivered` sem data.
- [ ] Aprovar DDL de auditoria/checkpoints; revisar constraints, FKs e índices.
- [ ] Definir versão imutável do contrato e identificador do código.
- [ ] Definir o que ocorre com STAGING já preenchida quando o código/contrato mudar; nunca sobrescrever silenciosamente.
- [ ] Aprovar validação Decimal, suporte a expoente, limites e exemplos de erro.
- [ ] Manter somente FK técnica à RAW nas tabelas STAGING; validar refs de negócio sem bloquear a linha.
- [ ] Aprovar política explícita para cada warning que pode entrar em CURATED.
- [ ] Implementar testes da matriz da seção 9 antes de executar o pipeline.
- [ ] Definir observabilidade sem expor conteúdo pessoal/credenciais.
- [ ] Fazer reconciliação por fonte: `raw = staging = valid + warning + invalid` e confirmar linhas por chave de origem.

## 13. Execução e limitações desta missão

- Criado somente `docs/data-quality/mission-018-transform-design.md`.
- A consulta temporal foi um `SELECT` agrupado por status e executado com `transaction_read_only=on`; também foram consultados o estado da execução RAW, nullability de CURATED e tipos de constraints de STAGING.
- Resultado confirmado: banco `olist_db`, PostgreSQL 18.7; `raw.import_run` `run_id=1` está `succeeded` com 9 arquivos e 1.550.922 registros; a matriz temporal acima totaliza 99.441 pedidos.
- `README.md` da raiz não existe; `database/README.md` foi consultado.
- Nenhum teste de implementação foi executado. O DDL do bloco é apenas texto Markdown e não foi enviado ao PostgreSQL.
- Nenhum dado, tabela, schema, importador, ambiente, Docker ou volume foi alterado; nenhuma dependência instalada; sem staging, commit ou push.

## 14. Decisão aprovada posteriormente — Missão 025

A recomendação da seção 3 para ausência inesperada de timestamp em pedidos `delivered` foi formalmente aprovada com o código `unexpected_missing_delivered_timestamp` e severidade `warning`. Cada timestamp ausente permanece NULL em STAGING, sem inferência; múltiplos campos ausentes geram múltiplos avisos na mesma linha. Essa política não bloqueia o lote e os registros são elegíveis para CURATED conforme a política específica, desde que as outras regras sejam atendidas.

As demais regras de domínio apontadas como pendentes neste documento continuam pendentes. Uma ausência inesperada de timestamp para outros status continua seguindo a política já especificada para esse status; esta decisão não altera tais casos.
