# Missão 032-C — Relatório de proveniência das categorias

## Resultado

A validação de `curated.product_categories` agora mantém resultados separados para as duas verificações de proveniência. A contagem de traduções inválidas/policy-disallowed não é mais sobrescrita pela contagem de categorias sem tradução. Assim, um produto válido com a mesma categoria não encobre uma tradução inválida quando a linha CURATED declara que usou essa tradução.

Os quatro novos cenários passaram, e os 30 testes existentes continuaram aprovados: **34 testes — OK** em PostgreSQL 18.7 isolado.

## Regras aplicadas

- Categoria que referencia uma linha de tradução: exige origem STAGING `valid` sem erros, ou `warning` com pelo menos um erro e todos os códigos/severidades autorizados para aquele destino.
- Tradução `invalid` ou `pending`, `valid` com erros, `warning` vazio ou warning com código não autorizado bloqueia a publicação.
- Categoria sem referência de tradução permanece permitida quando existe ao menos um produto da mesma categoria com STAGING `valid` e sem erros.
- Os warnings aprovados anteriormente não foram alterados.

## Testes executados

Comando:

```powershell
.\.venv314\Scripts\python.exe -m unittest tests.test_versioning_migrations_postgres -v
```

Resultado final: `Ran 34 tests — OK`. As migrations `001`–`010` aplicaram na ordem prevista no banco descartável.

Novos cenários:

1. Produto válido com tradução inválida utilizada: publicação rejeitada.
2. Tradução warning não autorizada utilizada: publicação rejeitada.
3. Categoria sem tradução, justificada por produto válido: publicação aceita.
4. Tradução válida utilizada: publicação aceita.

Nos dois cenários negativos, o trigger de escrita de categorias foi desabilitado e reabilitado dentro da transação do banco descartável somente para inserir proveniência sintética que o trigger normalmente já rejeitaria. Isso permite verificar também a defesa independente em `assert_release_complete`. A transação foi revertida pelo teste; não houve essa operação em qualquer banco do projeto.

A primeira execução da suíte revelou um parêntese ausente na consulta SQL recém-alterada; o SQL foi corrigido e a suíte integral foi executada novamente com sucesso.

## Ambiente isolado

- Imagem `postgres:18.7`; versão reportada: `18.7 (Debian 18.7-1.pgdg13+5)`.
- Container `olist-pg-mission-032c`, ID `670c7c3bfd0416b146ae2195d838db2aab6d4ad3ae21f9359cbfb4254084a344`.
- Endpoint exclusivo `127.0.0.1:55437`, banco sintético `olist_db`, usuário temporário `mission032`.
- Sem volume Docker; credencial aleatória mantida em memória e não impressa.
- O container foi parado e removido após a execução.

O banco definitivo `olist_db`, as migrations aplicadas nele, o Compose, `.env`, volumes do projeto, dados RAW e ZIP real não foram acessados ou alterados.

## Arquivos modificados ou criados

- Modificado `database/sql/010_release_activation_views.sql`: contadores distintos para proveniência traduzida e sem tradução; validação estrita de status e erros na linha de tradução utilizada.
- Modificado `tests/test_versioning_migrations_postgres.py`: quatro cenários sintéticos de proveniência.
- Modificado `database/README.md`: documentação das duas regras de proveniência e seus estados.
- Criado este relatório.

Não houve operação Git. A Missão 033 não foi iniciada.
