# Missão 032-B — Relatório de validação da elegibilidade

## Resultado

A validação da publicação agora recalcula `eligible_count` e `ineligible_count` a partir dos registros STAGING associados ao transform run. Uma reconciliação aritmética isolada não é suficiente: as contagens declaradas pelo promotor precisam corresponder aos status e às políticas de warnings observados no banco.

A suíte de integração terminou com **30 testes aprovados** em PostgreSQL 18.7 temporário. As migrations `001`–`010` foram aplicadas somente no banco descartável da suíte. Nenhuma consulta ou alteração foi feita no banco definitivo `olist_db`.

## Regra validada

- `valid` sem erros é elegível. Um registro `valid` com erros ou status desconhecido é inconsistência e impede a publicação.
- `invalid` é inelegível.
- `pending` impede a publicação.
- `warning` só é elegível quando possui pelo menos um erro, todos os erros têm severidade `warning`, e todos os códigos estão permitidos tanto pela auditoria do destino quanto pela lista aprovada para a tabela. Warnings fora da política são inelegíveis.
- `ineligible_count` é conferido contra a população de origem menos as linhas elegíveis recalculadas. Assim, não é possível declarar registros válidos inelegíveis apenas para fechar a soma.
- Para `product_categories`, o universo permanece a união distinta das categorias não vazias de produtos e traduções. A elegibilidade é recalculada por categoria: basta uma origem válida sem erros em produto ou uma origem de tradução elegível. A regra de categorias sem tradução e a proveniência exigida pelos triggers foram preservadas.

Os códigos autorizados permanecem os já documentados: `invalid_temporal_sequence` e `unexpected_missing_delivered_timestamp` para pedidos; `outside_expected_geography` para geolocalização. Nenhuma nova política foi adicionada.

## Testes de integração

Comando executado:

```powershell
.\.venv314\Scripts\python.exe -m unittest tests.test_versioning_migrations_postgres -v
```

Resultado: `Ran 30 tests — OK`.

Os testes novos comprovam que:

1. Um registro válido declarado inelegível é rejeitado.
2. A omissão de uma de duas linhas válidas é rejeitada.
3. Uma linha `invalid` contabilizada como inelegível, sem promoção, pode compor uma release válida.
4. Um warning autorizado não pode ser declarado inelegível.
5. Um warning não autorizado, corretamente inelegível e não promovido, pode ser reconciliado.
6. Uma promoção legítima com contagens reconciliadas continua validando.

Os testes existentes continuaram passando, incluindo os cenários de warning aprovado e rejeição de warning não aprovado.

## Isolamento e segurança

- PostgreSQL `18.7 (Debian 18.7-1.pgdg13+5)`, imagem `postgres:18.7`.
- Endpoint do teste: `127.0.0.1:55437`; banco e usuário de teste: `olist_db` e `mission032`.
- Container temporário: `olist-pg-mission-032b`, ID `00f74a6dc2835d643f7eadb9bd8a774c662cd2025dfe2c0920f35bb33b20666f`.
- O container não usou volume; a senha foi gerada em memória e não impressa.
- Dados sintéticos foram usados exclusivamente nessa instância efêmera; as alterações de cada teste foram revertidas e a instância inteira foi removida ao final.
- O container temporário foi parado e removido ao final. Nenhum volume do projeto foi usado ou removido.
- Não houve conexão ao PostgreSQL definitivo, uso do ZIP real, execução de transformação real, nem operação Git.

A primeira tentativa com mount `tmpfs` não ficou pronta e foi encerrada sem deixar container ou volume. A execução final usou o filesystem efêmero do container, sem mounts, e concluiu os 30 testes.

## Arquivos modificados ou criados

- Modificado `database/sql/010_release_activation_views.sql`: recálculo da elegibilidade e validação das contagens antes da publicação.
- Modificado `tests/test_versioning_migrations_postgres.py`: fixtures e seis testes de elegibilidade.
- Modificado `database/README.md`: documentação da regra por status, warnings e categorias.
- Criado este relatório.

As migrations `001`–`009`, Compose, `.env`, volumes, RAW real e demais dados não foram alterados. A migration 010 **não foi aplicada ao banco definitivo**; qualquer execução futura nele requer autorização própria. A Missão 033 não foi iniciada.
