# Missão 032-A — Relatório de hardening

## Resultado

Os cinco pontos de hardening foram implementados e validados em PostgreSQL 18.7 descartável. As migrations `001`–`010` aplicaram em sequência no banco principal do teste; **24 testes de integração passaram**. A migration 008 também foi ensaiada em dois bancos auxiliares do mesmo container, com STAGING ou CURATED preenchidas, e abortou antes de qualquer alteração estrutural.

O PostgreSQL definitivo `olist_db` não foi conectado nem alterado. Não foram usados o ZIP, dados Olist reais, serviços/volumes do Compose para os testes.

## Ambiente isolado e identidade confirmada

- Imagem: `postgres:18.7`.
- Container temporário: `olist-pg-mission-032a`, ID da execução final `a84bc3d3a2038b5285388caf5b4762073715d71318999c5274ef388c2c9aff50`.
- Conexão da suíte: banco `olist_db`, usuário `mission032`, host `127.0.0.1`, porta publicada `55437`.
- PostgreSQL reportou endereço interno `172.17.0.2`, porta `5432`; o cliente confirmou que usava o endpoint exclusivo `127.0.0.1:55437`.
- Armazenamento em `tmpfs`, sem volume Docker; senha temporária gerada em memória e nunca impressa.
- Container standalone, sem rede ou volume do Compose do projeto.
- Ao terminar, o container `--rm` foi parado. Os dois bancos auxiliares criados pelo teste para as precondições de 008 também foram descartados. Nenhum recurso preexistente foi removido.

A suíte recusa versão diferente de PostgreSQL, banco/usuário diferentes, outro host/porta e schemas de projeto já presentes. Não lê `.env`.

## Correções implementadas

### Auditoria por tabela de destino

`curated.promotion_table_run` foi adicionada em 007. Para cada tabela registra `source_count`, elegíveis, promovidos, elegíveis não promovidos, inelegíveis, códigos de warning permitidos, estado, timestamps e código de erro sanitizado.

As constraints exigem `source = eligible + ineligible` e `eligible = promoted + not_promoted`. Uma tabela só fica `succeeded` quando todos os elegíveis foram promovidos. A publicação exige nove auditorias completas, reconcilia as contagens de cada tabela física CURATED, verifica o universo de origem em STAGING e compara os status de linha com as contagens de arquivo, lote e execução.

Elegibilidade pode ser menor que a população STAGING. Linhas inválidas, pendentes e warnings sem política permanecem fora da promoção; os totais inelegíveis ficam registrados. A reconciliação também verifica que nenhuma linha CURATED vem de STAGING `invalid`/`pending` ou de warning não permitido. Categorias sem tradução são mantidas se derivadas de produto STAGING elegível. Códigos permitidos hoje seguem as decisões documentadas: `invalid_temporal_sequence` e `unexpected_missing_delivered_timestamp` para pedidos; `outside_expected_geography` para geolocalização. Outros warnings são bloqueados.

### Proteção de versões concluídas e publicação

- Runs STAGING concluídos, auditorias de arquivo bem-sucedidas, lotes committed e respectivas linhas ficam imutáveis. Runs ainda incompletos podem ser retomados em faixas não committed.
- `promotion_run`, auditorias por destino e linhas CURATED ficam imutáveis após conclusão da promoção.
- Releases começam como `candidate`; só `curated.validate_release(release_id)` pode torná-los `validated`, após reconciliação. Releases validados e eventos não podem ser alterados ou removidos.
- UPDATE/DELETE/TRUNCATE são protegidos nas estruturas versionadas; os testes cobrem linhas, auditorias, histórico e ponteiro.
- O ponteiro ativo e a inserção de eventos só aceitam operações autorizadas pelas funções `validate_release`, `activate_release` e `rollback_release`. Um token UUID aleatório fica em tabela sem acesso de `PUBLIC`; as funções `SECURITY DEFINER` o usam somente durante a instrução e restauram a configuração da sessão. DML direto não consegue habilitar o trigger com um valor GUC previsível.
- DML sobre ponteiro/eventos e EXECUTE das funções de publicação foram revogados de `PUBLIC`. Um papel de runtime ainda precisa receber GRANTs explícitos; nenhum papel de aplicação foi presumido. Owner/superuser continua sendo privilegiado e deve ser protegido operacionalmente.

### Isolamento e rollback

O banco implementa um único conjunto Olist lógico: CHECKs exigem `dataset_key = 'olist'` em releases, ponteiro e eventos. As views ativas também filtram essa chave e obtêm STAGING/CURATED da mesma release.

Rollback percorre a cadeia de ativações, ignorando eventos de rollback como novo ponto de retorno. A sequência testada A→B→C→B→A mantém os eventos append-only e não alterna de volta para C.

### Pré-condições de 008

008 agora conta as nove tabelas STAGING e as nove CURATED antes de remover qualquer FK ou alterar estrutura. Se qualquer uma contiver linhas, lança erro identificando schema/tabela e total. Os dois ensaios em bancos auxiliares confirmaram que, após o erro, `transform_run_id` não apareceu nas tabelas STAGING e a PK original permaneceu.

## Migrations e testes

Cada migration `001`–`010` foi aplicada com resultado PASS na suíte final. Ela verificou 66 FKs, nenhuma constraint não validada e nenhum índice inválido.

Comando executado:

```powershell
\.venv314\Scripts\python.exe -m unittest tests.test_versioning_migrations_postgres -v
```

Resultado final: **Ran 24 tests — OK**.

Os testes incluem auditoria ausente/incompleta/divergente, rejeição de linha inválida e aceitação de warning aprovado, mutação de transform e promoção concluídos, proteção de CURATED publicado, alterações diretas no ponteiro, isolamento `dataset_key`, rollback A→B→C→B→A, falha sem troca do ponteiro ativo, nova candidata sem mudança da versão ativa, guards de 008 para STAGING e CURATED, e TRUNCATE protegido.

## Arquivos modificados ou criados

- Modificado `database/sql/007_promotion_release_control.sql`: auditoria por destino, singleton de dataset e validação de release protegida.
- Modificado `database/sql/008_staging_run_versioning.sql`: precondição de CURATED antes de qualquer DDL.
- Modificado `database/sql/010_release_activation_views.sql`: reconciliação de promoção, policies de warning, imutabilidade, ponteiro protegido e rollback sequencial.
- Modificado `tests/test_versioning_migrations_postgres.py`: identidade estrita do endpoint, fixtures completas e 24 cenários PostgreSQL isolados.
- Atualizado `database/README.md` com contagens, elegibilidade, políticas, singleton, grants e proteções.
- Criado este relatório.

`009_curated_promotion_versioning.sql`, runner, migrations `001`–`006`, `.env`, Compose, dados e volumes não foram alterados nesta missão.

## Limitações e próximo passo

O banco valida contagens e garante que linhas efetivamente promovidas sejam elegíveis segundo status e códigos aprovados. A seleção de elegibilidade por regra de negócio continua sendo calculada pelo futuro promotor; a auditoria registra os totais e a política aplicada, mas não armazena uma decisão individual para cada linha excluída. O promotor precisa produzir esses totais a partir de regras versionadas e reprodutíveis.

O runner/promotor atual não foi adaptado nem testado para escrita no novo modelo. Os grants do papel de runtime e a integração do promotor precisam de missão própria. Nenhuma migration foi executada no banco real, nenhum volume do projeto foi usado/removido e nenhuma operação Git foi realizada. Pare aqui e aguarde revisão da Missão 032-A; não iniciar a Missão 033.
