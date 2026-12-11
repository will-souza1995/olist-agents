# Estrutura PostgreSQL Olist

## Ledger de migrations e papéis runtime (Missão 037)

`sql/000_migration_ledger.sql` e `src/migration_ledger.py` implementam a execução auditável futura: checksum SHA-256, UUID da tentativa, versão do PostgreSQL, estados `running`/`succeeded`/`failed`/`interrupted` e `baseline_verified`, além de serialização por advisory lock. O bootstrap 000 deve ser criado e registrado atomicamente pelo runner. Um baseline é uma observação verificada, nunca afirma execução histórica. Estados ambíguos bloqueiam retry até reconciliação humana; não use a ledger para afirmar que migrations anteriores foram executadas quando isso não foi observado.

`sql/011_runtime_privileges.sql` define grants de grupos `NOLOGIN` para consumidor, ingestão, transformação, promoção, aprovação de release e administração. Os grupos precisam ser provisionados pelo DBA antes do SQL. O bootstrap da ledger e os grants foram validados somente em PostgreSQL 18.7 descartável nesta missão; não foram aplicados ao banco definitivo. Consulte [`mission-037-operational-runbook.md`](../docs/data-quality/mission-037-operational-runbook.md) para a matriz de privilégios, backup/restore e sequência operacional.

Os testes PostgreSQL da Missão 037 exigem `MISSION037_TEST_DSN` apontando exclusivamente para host loopback, porta 55437, banco dedicado `mission037_test` (ou banco de teste explicitamente isolado) e usuário com prefixo `mission037_`. Nunca configure essa variável com credenciais do banco oficial.

Esta pasta contém a estrutura versionada para `raw`, `staging` e `curated`. Uma anotação histórica deste README afirmava que `001` a `006` haviam sido aplicadas; a reconciliação posterior identificou divergências (incluindo índices ausentes da `005`) e não encontrou ledger confiável. Portanto, essa anotação não comprova o estado atual do banco definitivo. As migrations `007` a `010` preparam versionamento e publicação e só podem ser aplicadas depois de inventário read-only, backup restaurável, reconciliação de objetos e autorização específica.

## Ordem proposta

1. `sql/001_schemas.sql`
2. `sql/002_raw_tables.sql`
3. `sql/003_staging_tables.sql`
4. `sql/004_curated_tables.sql`
5. `sql/005_indexes.sql`
6. `sql/006_staging_transform_audit.sql`
7. `sql/007_promotion_release_control.sql`
8. `sql/008_staging_run_versioning.sql`
9. `sql/009_curated_promotion_versioning.sql`
10. `sql/010_release_activation_views.sql`

Os arquivos contêm DDL de bootstrap e não substituem uma estratégia de migrações para alterações futuras. `CREATE ... IF NOT EXISTS` evita erro simples de objeto já existente, mas não corrige uma definição antiga incompatível.

Execute os arquivos SQL nessa ordem: `001` cria os schemas; `002` cria auditoria e RAW; `003` cria STAGING depois de RAW; `004` cria CURATED depois de STAGING; `005` cria os índices; `006` cria checkpoints de transformação; `007` cria promoção/releases; `008` versiona STAGING; `009` versiona CURATED; `010` cria views e funções de ativação/rollback. `008` e `009` verificam que as respectivas tabelas estão vazias e interrompem em vez de tentar backfill. Após gravações versionadas, essas migrations são forward-only e não devem ser revertidas removendo colunas ou constraints.

## RAW e preservação

As nove tabelas RAW mantêm os nomes e cabeçalhos originais. Todos os valores de origem são armazenados como `TEXT NOT NULL`; campos vazios do CSV permanecem como string vazia (`''`). O texto literal `\N` também permanece texto. O importador nunca envia Python `None` para colunas RAW. A chave técnica `(source_file_id, source_row_number)` identifica o registro de origem e permite conteúdo repetido em linhas distintas. `source_row_number` é o número do registro lógico CSV, não o número físico da linha, porque campos de texto podem conter quebras de linha.

O plano de ingestão usa `Copy.write_row()` em modo de adaptação por linha, sem opções de formato CSV no COPY; assim, as strings vazias do parser são enviadas como strings vazias. O importador envia strings para todas as colunas RAW e nunca envia `None`. A estratégia completa para valores vazios e tokens explícitos está documentada em [Importação planejada](#importação-planejada).

O ZIP permanece a fonte imutável. O conteúdo RAW preserva os valores lógicos decodificados do CSV; a preservação byte a byte continua sendo responsabilidade do ZIP original e de seu checksum.

## Regra de vazio por coluna em STAGING

RAW não converte vazios em `NULL`. Em STAGING, usar `NULLIF(valor, '')` somente para as colunas abaixo, onde vazio representa ausência no arquivo observado:

| Arquivo / tabela | Colunas STAGING que aceitam `NULL` por vazio |
|---|---|
| `olist_orders_dataset.csv` | `order_approved_at`, `order_delivered_carrier_date`, `order_delivered_customer_date` |
| `olist_order_reviews_dataset.csv` | `review_comment_title`, `review_comment_message` |
| `olist_products_dataset.csv` | `product_category_name`, `product_name_lenght`, `product_description_lenght`, `product_photos_qty`, `product_weight_g`, `product_length_cm`, `product_height_cm`, `product_width_cm` |

As demais colunas não têm regra de vazio para `NULL`: um campo vazio permanece `''` para texto, ou recebe estado `invalid` e erro de validação se for obrigatório e tipado como número/data. Qualquer alteração nessa lista exige atualização documentada. Valores malformados não são descartados: a linha permanece em RAW e STAGING registra `validation_status` e códigos/campos em `validation_errors`, sem copiar texto pessoal para mensagens de erro.

## Conversões inválidas em STAGING

O importador deve converter e validar cada campo antes de enviar a linha tipada à STAGING. Se a conversão falhar, o valor original continua intacto na RAW; a coluna tipada correspondente recebe SQL `NULL`, `validation_status` recebe `invalid` e `validation_errors` registra pelo menos `column` e um código estável de erro. A linha continua sendo gravada na STAGING com `source_file_id` e `source_row_number`; não truncar, descartar ou sobrescrever o dado original.

Exemplos de códigos (nomes propostos para o contrato do importador):

| Situação | Valor tipado na STAGING | Exemplo de erro |
|---|---|---|
| `ABC` em uma coluna `NUMERIC` | SQL `NULL` | `{"column":"price","code":"invalid_numeric"}` |
| Data fora do formato aceito em uma coluna `TIMESTAMP` | SQL `NULL` | `{"column":"order_purchase_timestamp","code":"invalid_timestamp"}` |
| Campo vazio em coluna numérica obrigatória | SQL `NULL` | `{"column":"payment_value","code":"empty_required_numeric"}` |

Os nomes de coluna nos exemplos são ilustrativos; o importador deve registrar o campo que falhou na linha concreta. `validation_errors` pode incluir o tipo esperado e uma mensagem técnica curta, mas nunca o valor rejeitado, comentários de avaliação ou dados pessoais. Para campos opcionais com regra aprovada, vazio vira SQL `NULL` sem ser classificado como erro; a lista de exceções está na seção anterior. Um token explícito de nulo só é reconhecido quando houver regra específica por arquivo e coluna.

Para os seis campos de CEP/UF, a validação de comprimento ocorre antes da gravação tipada. Como STAGING os mantém em `TEXT`, valores longos podem permanecer intactos na STAGING com `invalid` e código como `max_length_exceeded`; CURATED só recebe os valores aprovados e mantém os limites `VARCHAR` definidos no DDL.

A promoção para CURATED considera somente linhas `valid`. Linhas `warning` exigem uma regra explícita antes da promoção; linhas `invalid` permanecem em RAW/STAGING com sua origem e motivo. A reconciliação da carga deve reportar essas contagens para que a exclusão lógica de uma linha inválida nunca fique oculta.

## Tipos e chaves

- IDs e códigos postais são texto; CEP nunca é chave única.
- Valores monetários usam `NUMERIC`, evitando ponto flutuante e arredondamento por escala fixa.
- Datas de origem são `TIMESTAMP WITHOUT TIME ZONE`; as strings observadas não carregam fuso horário.
- `customer_unique_id` não é PK nem `UNIQUE`.
- A geolocalização permanece linha a linha, com chave técnica de proveniência. Não há deduplicação nem unicidade por CEP.
- Em RAW e STAGING, a chave de proveniência não é chave de negócio. As PKs relacionais aparecem somente em CURATED.
- `product_name_lenght` e `product_description_lenght` permanecem com a grafia original em RAW/STAGING. CURATED usa os nomes corrigidos apenas com mapeamento documentado no DDL.
- Categorias sem tradução são mantidas em `curated.product_categories`, com tradução opcional.

## Auditoria e idempotência

`raw.import_run` registra o checksum SHA-256 do ZIP e o estado geral; `raw.source_file` identifica cada CSV por nome e checksum e registra o tamanho descompactado; `raw.import_file_run` registra o resultado por arquivo e execução. A contagem de registros exclui o cabeçalho. A chave `(source_file_id, source_row_number)` impede inserir novamente a mesma linha da mesma versão do arquivo, sem deduplicar linhas iguais em posições diferentes.

O importador futuro deve calcular os checksums antes de carregar, registrar `running`, e carregar cada arquivo em transação. Um checksum já concluído deve ser marcado como `skipped` sem reimportação. Uma versão com checksum diferente é outra origem e deve permanecer rastreável. Divergência entre registros lidos, inseridos e auditados marca falha; não usar `ON CONFLICT DO NOTHING` para esconder contagens inesperadas.

## Importação planejada

O caminho recomendado é Python com `zipfile`/`csv` e Psycopg 3 usando `COPY FROM STDIN`, sem extrair o arquivo original para dentro do container. Ler registros lógicos com o parser CSV e enviá-los com `Copy.write_row()` em modo de adaptação por linha, sem opções `FORMAT CSV`, `NULL` ou `DELIMITER` no comando COPY. O parser entrega campos vazios como `''`; o importador deve passar strings (inclusive `''`) e nunca convertê-las implicitamente em `None`. Assim, RAW recebe os valores textuais originais; os tokens textuais que eventualmente representem nulo também permanecem texto em RAW.

Valores nulos explícitos só devem ser interpretados em STAGING com uma regra configurada por arquivo e coluna. Por padrão, nenhum token textual (`NULL`, `\N` ou outro) é considerado nulo. Se uma fonte documentar um token específico, o pré-validador deve confirmá-lo e a conversão para Python `None`/SQL `NULL` deve ocorrer somente na coluna e camada aprovadas. Isso mantém campos vazios `''` distintos de valores nulos explícitos. Psycopg documenta que `write_row()` adapta valores Python, mas não deve ser combinado com opções COPY de formato; PostgreSQL CSV, por sua vez, usa regras próprias de aspas para distinguir vazio e nulo.

Antes da carga, validar membros, nomes, ordem dos cabeçalhos, codificação UTF-8, delimitador vírgula, quoting e número de campos. Para o CSV de avaliações, usar explicitamente aspas duplas com `doublequote=True`; o detector automático de dialeto já foi observado inferindo esse detalhe incorretamente.

### Limites de tamanho na STAGING

Os seis campos STAGING de prefixo postal e estado são `TEXT`, para que um valor longo não cause erro de tamanho antes do registro da inconsistência. A lógica de validação deve conferir o limite de cinco caracteres dos prefixos e dois caracteres das UFs; valores acima do limite permanecem intactos na STAGING, recebem `validation_status = 'invalid'` e um erro por coluna em `validation_errors`. Não truncar. RAW permanece intacta. CURATED mantém `VARCHAR(5)`/`VARCHAR(2)` e só recebe valores aprovados pela validação.

### Ordem de carga CURATED

Carregar STAGING a partir de RAW e validar todas as linhas antes de iniciar CURATED. Depois, respeitar as dependências das FKs:

1. `curated.customers` e `curated.sellers`.
2. `curated.product_categories`, formada pela união das categorias não vazias de `staging.olist_products_dataset` com as categorias de `staging.product_category_name_translation`; juntar a tradução com `LEFT JOIN`. Categoria sem tradução permanece com tradução em `NULL`. Produtos com categoria vazia permanecem em `curated.products` com categoria `NULL`.
3. `curated.products` e `curated.orders` (após clientes e categorias); `curated.geolocation` pode ser carregada independentemente e continua linha a linha, sem deduplicação ou chave por CEP.
4. `curated.order_items`, `curated.order_payments` e `curated.order_reviews`, depois de pedidos, produtos e vendedores.

Promover apenas linhas STAGING `valid`. Linhas `warning` precisam de regra explícita; linhas `invalid` permanecem rastreáveis em RAW/STAGING e devem constar na reconciliação da carga.

O ambiente `.venv314` usa Python 3.14.5 e Psycopg 3.3.9 com o extra binário, instalado na Missão 009. Para reproduzir a instalação nesse ambiente:

```powershell
.\.venv314\Scripts\python.exe -m pip install "psycopg[binary]"
```

Execute o comando no PowerShell a partir da raiz. Não atualize outros pacotes como parte da instalação do driver.

## `.gitignore`

As regras no `.gitignore` ignoram ZIPs/CSVs em `data/raw/` e diretórios locais de dados processados, staging e exportação. Elas não apagam dados do disco e não removem arquivos que já estejam rastreados pelo Git.

## Importador RAW

O código do importador fica em `src/ingestion/`. Ele lê o ZIP diretamente, sem extrair nem alterar o arquivo original. O mapeamento CSV → tabela e a ordem exata das colunas estão centralizados em `manifest.py`; os nomes não são inferidos de entradas externas.

Na raiz do projeto, a validação padrão é:

```powershell
.\.venv314\Scripts\python.exe -m src.ingestion --dry-run
```

Sem argumentos, o comportamento também é `dry-run`. Esse modo não conecta ao PostgreSQL e não escreve nas tabelas de auditoria. Ele valida os nove nomes, cabeçalhos e sua ordem, UTF-8, vírgula, regras de aspas/escaping, número de campos por registro lógico e caracteres NUL; calcula SHA-256 do ZIP e de cada CSV e conta registros sem contar linhas físicas. O parser usa `doublequote=True`, inclusive explicitamente para avaliações. O relatório não exibe valores de linhas.

A carga real existe como comando, mas exige a opção explícita abaixo e não deve ser usada sem autorização da missão correspondente:

```powershell
.\.venv314\Scripts\python.exe -m src.ingestion --load
```

O modo de carga lê as credenciais do `.env`, exige `POSTGRES_DB=olist_db`, valida antes das escritas que o servidor é PostgreSQL 18 e que os três schemas contêm as 30 tabelas esperadas. Não imprime credenciais ou a string de conexão. `POSTGRES_HOST` só aceita `127.0.0.1`, `localhost` ou `::1` (padrão `127.0.0.1`); destinos externos são recusados. A porta configurável por `POSTGRES_PORT` é 5432 por padrão.

### Preservação e COPY

As strings são enviadas por `psycopg` 3 usando `COPY FROM STDIN` e `Copy.write_row()`, sem opções `FORMAT CSV`, `NULL` ou `DELIMITER`. Cabeçalhos são comparados literalmente à lista aprovada. O parser fornece strings para todas as células: vazio permanece `''`, `\\N` permanece texto, `NULL` permanece texto, espaços não são removidos e linhas repetidas em posições diferentes não são deduplicadas. `source_row_number` começa em 1 para o primeiro registro de dados (cabeçalho excluído) e conta registros lógicos CSV, mesmo quando um campo contém quebras de linha. `ingested_at` usa o `DEFAULT` definido no DDL.

### Auditoria, idempotência e transações

1. Antes de acessar o banco, o ZIP inteiro é validado e seus checksums/contagens são calculados. O modo `--load` repete a validação e compara os resultados antes de abrir a conexão de escrita.
2. Um advisory lock de sessão serializa execuções do importador. Um ZIP com checksum que já tenha uma execução `succeeded` é validado contra sua auditoria e torna-se no-op.
3. Uma execução nova e suas nove linhas `pending` em `raw.import_file_run` são registradas em uma transação. Execuções anteriores `running`, `partial` ou `failed` só são retomadas após verificar a correspondência dos nove arquivos, checksums, metadados e contagem real em RAW. Durante um estado `running`, o total agregado pode estar defasado se o processo caiu após confirmar um arquivo; os registros auditados por arquivo e suas contagens RAW são a referência para a retomada. Estados terminais precisam reconciliar exatamente seus totais e estados por arquivo. Um estado `loading` persistido ou qualquer divergência interrompe a retomada para revisão; o programa não apaga nem sobrescreve dados.
4. Cada arquivo tem uma única transação contendo a mudança para `loading`, o registro de `raw.source_file` quando necessário, todas as linhas COPY, a reconciliação das contagens e o estado `loaded`/`skipped`. Se qualquer etapa falhar, a transação do arquivo reverte por inteiro. Em uma transação separada, o importador registra `failed` com apenas um código/tipo técnico, sem conteúdo de comentários ou valores da linha.
5. Depois de todos os arquivos, outra transação finaliza `raw.import_run` como `succeeded`, `partial` ou `failed`. Uma interrupção abrupta pode deixar a execução geral em `running`; numa nova tentativa, linhas `loaded`/`skipped` são verificadas e preservadas, enquanto `pending`/`failed` podem ser retomadas somente se não houver dados órfãos. Nenhum arquivo é apagado ou recarregado para “resolver” divergência.

Um CSV com mesmo nome e SHA-256 já registrado só é `skipped` se uma execução anterior provar a carga completa e a contagem física da tabela RAW corresponder. Mesmo nome com checksum diferente é uma versão de origem diferente. `loaded_record_count` conta apenas registros fisicamente carregados nesta execução; registros `skipped` contam em `source_record_count`, mas não como linhas recém-carregadas. Não se usa `ON CONFLICT DO NOTHING`.

O código de carga não foi executado durante a construção/teste desta missão. Somente `--dry-run` e testes unitários são permitidos antes da autorização posterior.

### Teste de integração COPY (opt-in)

O teste controlado `tests/test_postgres_copy_integration.py` valida a estrutura e constraints da auditoria no banco, grava strings artificiais em uma tabela PostgreSQL `TEMP`, e confere campos vazios, `NULL`, `\\N`, aspas, vírgulas e quebras de linha. Em seguida provoca uma exceção dentro de uma transação real e confirma que o COPY revertido não ficou na tabela temporária. Antes/depois, compara as contagens das nove tabelas RAW e das três tabelas de auditoria. A contagem inicial pode ser zero ou conter dados de uma carga anterior; o requisito é que não se altere durante o teste.

## Auditoria e checkpoints da transformação RAW → STAGING

A migração `sql/006_staging_transform_audit.sql` define três níveis de acompanhamento:

- `staging.transform_run`: uma execução lógica para uma importação RAW e uma versão fixa do contrato e do código. A chave única por `raw_import_run_id`, hash do contrato e fingerprint do código evita criar duas execuções lógicas equivalentes.
- `staging.transform_file_run`: estado, checksum, tabela-alvo, contagens e tentativas para cada CSV dentro da execução.
- `staging.transform_batch`: checkpoint para uma faixa inclusiva de `source_row_number`, com contagens e estado `pending`, `running`, `committed` ou `failed`.

Estados do run: `running`, `succeeded`, `partial`, `failed`. Estados do arquivo: `pending`, `running`, `succeeded`, `partial`, `failed`. Os limites de tentativas no DDL são 0–1000 para arquivo/lote e 1–1000 para a execução lógica. `error_code` aceita somente códigos curtos em minúsculas com números e sublinhados; mensagens livres ou valores rejeitados não são armazenados.

As FKs compostas vinculam o checksum da importação à linha `raw.import_run`, e vinculam cada arquivo à mesma combinação de `run_id`, nome, `source_file_id` e checksum em `raw.import_file_run`, além da identidade correspondente em `raw.source_file`. Índices únicos auxiliares em tabelas RAW fornecem as chaves compostas necessárias; não alteram dados de origem.

Um lote só deve ficar `committed` na mesma transação PostgreSQL que grava todas as linhas STAGING daquele intervalo. Assim, após queda de conexão, linhas e checkpoint estão ambos confirmados ou ambos revertidos. A aplicação deverá retomar a partir dos lotes confirmados, sem reenviar às cegas um lote de estado incerto, e reconciliar contagens por arquivo e execução.

As constraints verificam limites, contagens, intervalos e estados, mas não garantem continuidade entre faixas diferentes. Antes de concluir um arquivo, a aplicação ainda deverá verificar ordenação sem sobreposição, ausência de lacunas, início em `source_row_number = 1`, término na última linha esperada e soma dos tamanhos dos lotes igual à contagem do arquivo. A validação deve ocorrer dentro da transação de finalização e ser repetida ao reconciliar uma execução após falha.

`006_staging_transform_audit.sql` foi aplicada no banco local na Missão 020. Qualquer aplicação em outro ambiente continua dependendo de sua própria autorização e validação.

Para habilitá-lo no PowerShell, a partir da raiz:

```powershell
$env:RUN_POSTGRES_INTEGRATION = '1'
.\.venv314\Scripts\python.exe -m unittest discover -s tests -p 'test_postgres_copy_integration.py' -v
```

O teste não executa `--load`, não escreve nas tabelas RAW definitivas nem deixa uma tabela permanente. Sem a variável opt-in, ele é ignorado pela suíte unitária padrão.

## Versionamento STAGING, CURATED e releases

As migrations `007`–`010` permitem coexistência de versões, promovem resultados com auditoria por destino e publicam um release por um ponteiro único. `promotion_run` identifica o transform run e o fingerprint do modelo CURATED. `promotion_table_run` registra, para cada uma das nove tabelas CURATED, o universo de origem, elegíveis, promovidos, elegíveis não promovidos, inelegíveis, códigos de warning permitidos, estado e conclusão.

Na auditoria, `source_count = eligible_count + ineligible_count` e `eligible_count = promoted_count + not_promoted_count`. Um destino só conclui com `promoted_count = eligible_count` e `not_promoted_count = 0`. Além dessas igualdades, `curated.assert_release_complete` recalcula a elegibilidade usando as linhas STAGING do transform run: cada `valid` sem erros conta como elegível; `invalid` conta como inelegível; `pending` impede a publicação; e `warning` só conta como elegível quando todos os erros são warnings com códigos autorizados para o destino. Um `valid` com erros ou status desconhecido é inconsistência e impede a publicação. O banco compara os totais recalculados com `eligible_count` e `ineligible_count`, portanto o promotor não pode classificar arbitrariamente uma linha válida como inelegível para reconciliar a soma.

Para `product_categories`, o universo auditado continua sendo a união distinta das categorias não vazias de produtos e da tabela de traduções. A elegibilidade também é recalculada por chave distinta: uma categoria é elegível se vier de pelo menos um produto `valid` sem erros ou de uma linha de tradução válida/aviso autorizado. Isso preserva categorias originadas de produtos sem tradução; categorias cuja única origem é inválida ou warning não autorizado permanecem inelegíveis.

Na publicação, as duas formas de proveniência CURATED são verificadas separadamente. Uma categoria que referencia uma linha de tradução precisa ter origem STAGING `valid` sem erros ou `warning` cujos erros sejam todos warnings com códigos autorizados; status `invalid`, `pending`, `valid` com erros, warning sem erros e warning não autorizado bloqueiam a publicação. Uma categoria sem referência de tradução precisa ter pelo menos um produto STAGING `valid` sem erros com a mesma chave. Os resultados das duas verificações são mantidos em contadores independentes para que uma origem inválida não seja ocultada pela checagem de categorias sem tradução. A contagem de linhas CURATED com proveniência inelegível é testada apenas no ramo das tabelas comuns; o ramo de categorias consulta exclusivamente seus dois contadores específicos. No momento, o banco permite explicitamente `invalid_temporal_sequence` e `unexpected_missing_delivered_timestamp` em pedidos, e `outside_expected_geography` em geolocalização; nenhuma política de warning foi ampliada nesta revisão.

A publicação reconta as linhas CURATED, confere os status STAGING reais contra as auditorias de arquivo/lote/run e verifica a proveniência de cada linha promovida. Outros códigos de warning continuam bloqueados até uma política aprovada ser adicionada.

O banco atualmente suporta um único dataset lógico, com `dataset_key = 'olist'`; CHECKs bloqueiam outras chaves nas tabelas de release, ponteiro e evento. As 18 views `active_*` filtram esse conjunto e usam o mesmo `curated.active_release_context`, portanto STAGING e CURATED vêm da mesma release. Para várias instruções que precisam observar a mesma versão, capture `release_id` uma vez em uma transação consistente (por exemplo, `REPEATABLE READ`).

Uma release nasce `candidate`. `curated.validate_release(release_id)` só a valida após reconciliar transformação, checkpoints, nove auditorias de destino e linhas CURATED. Em seguida, `curated.activate_release('olist', release_id, approval_reference)` registra evento e altera o ponteiro na mesma transação. Migrations não criam release ativo automaticamente. `curated.rollback_release('olist', approval_reference)` desfaz uma ativação por vez seguindo a cadeia de ativações: A→B→C→B→A. Eventos são append-only.

As linhas e auditorias STAGING de runs/lotes concluídos, promoções concluídas, linhas CURATED de promoções concluídas, releases validados, eventos e ponteiro ativo têm triggers de proteção contra UPDATE/DELETE; TRUNCATE é bloqueado nas estruturas versionadas. Runs em andamento e faixas não confirmadas continuam graváveis para retomada. A validação do banco usa uma capacidade privada aleatória, não um GUC previsível. As funções de publicação são `SECURITY DEFINER`; o acesso direto ao ponteiro/eventos e a execução das funções é revogado de `PUBLIC`. O papel de runtime ainda precisa receber GRANTs explícitos em uma missão própria. O owner/superuser do banco continua sendo uma identidade privilegiada e deve ser restrito operacionalmente.

Cada linha STAGING tem chave `(transform_run_id, source_file_id, source_row_number)`; CURATED é escopada por `promotion_run_id` e `transform_run_id`, com FKs impedindo mistura de versões. `008` aborta antes de qualquer DDL se qualquer tabela STAGING ou CURATED contiver linhas. `009` também exige CURATED vazia. Não há backfill automático. Depois das primeiras gravações versionadas, `008` e `009` são forward-only; retenção/expurgo precisa de política própria.

### Pipeline Python STAGING → CURATED

O processo implementado em `src/promotion_runner.py` recebe uma conexão Psycopg já aberta e promove somente um `transform_run` `succeeded`. A função pública `run_staging_to_curated(connection, transform_run_id)` aceita apenas o banco `olist_db` em loopback e uma conexão sem transação pendente; ela não abre conexões, não lê o ZIP, não executa RAW→STAGING e não ativa releases. Credenciais e criação de conexão pertencem à camada chamadora.

Antes de gravar, o runner valida a cadeia RAW→STAGING: checksum do arquivo compactado, os nove arquivos do manifesto, checksums e contagens em `raw.source_file`/`raw.import_file_run`, faixa lógica e associação de cada linha RAW e STAGING, status e contagens de `transform_run`/`transform_file_run`, e cobertura contínua dos checkpoints `committed`. Uma divergência ou linha `pending` interrompe a promoção antes da criação de uma execução CURATED. Um advisory lock por `transform_run_id` serializa tentativas concorrentes.

Cada modelo CURATED recebe um fingerprint determinístico do código local, documentação de contrato e migrations aplicáveis, incluindo alterações locais ainda não commitadas. O par transform run/fingerprint identifica uma tentativa reexecutável. A ordem respeita as FKs: `customers`, `sellers`, `product_categories`, `products`, `orders`, `order_items`, `order_payments`, `order_reviews` e `geolocation`. Categorias são formadas pela união das chaves não vazias de produtos e traduções; a tradução é associada por `LEFT JOIN`, de modo que uma categoria sem tradução e seu produto não desapareçam. Os nomes de coluna de origem `product_name_lenght` e `product_description_lenght` são mapeados explicitamente aos nomes CURATED correspondentes.

As políticas mantêm o allowlist aprovado: pedidos aceitam somente `invalid_temporal_sequence` e `unexpected_missing_delivered_timestamp`; geolocalização aceita somente `outside_expected_geography`. `valid` sem erros é elegível; `warning` só é elegível se todos os códigos forem explicitamente autorizados para o destino; `invalid` é inelegível; `pending` bloqueia. Outros warnings e registros inválidos permanecem em STAGING e são contabilizados como inelegíveis, sem interromper a promoção de linhas elegíveis de outros destinos. Uma FK ou outra regra relacional que impeça inserir uma linha elegível falha o destino com erro sanitizado, em vez de descartá-la.

Cada destino tem transação própria: atualização do estado da auditoria, inserção das linhas e conclusão de `promotion_table_run` confirmam ou revertem juntas. Uma falha deixa os destinos anteriores reconciliados, registra o destino com estado/erro técnico e marca a execução como `partial` ou `failed`; uma nova chamada verifica os destinos já concluídos e retoma os demais sem duplicar linhas. Não são gravadas mensagens de erro nem valores rejeitados na auditoria.

Somente depois de nove auditorias `succeeded` e contagens reconciliadas o runner marca `promotion_run` como concluída, cria uma release `candidate` e chama `curated.validate_release`. A candidata validada continua inativa. Ativação ou rollback exigem chamada explícita das funções de publicação, com referência de aprovação, em operação separada.

`curated.product_categories` preserva a proveniência da tradução quando ela é utilizada. Para uma categoria sem tradução, o DDL guarda a chave da categoria e a origem é justificável indiretamente por produtos CURATED/STAGING elegíveis com a mesma categoria; a estrutura aprovada não possui colunas para uma origem de produto direta na linha da categoria. Nenhuma migration foi alterada para esta implementação.

Os testes unitários do runner podem ser executados com `python -m unittest tests.test_promotion_runner -v`. A integração PostgreSQL fica opt-in, em container PostgreSQL 18.7 isolado, e aplica as migrations somente no banco descartável antes de usar dados sintéticos. O runner não inclui comando `--load`, transformação de CSV ou ativação automática.
