# Observabilidade com Langfuse (self-hosted)

A linha do tempo de cada caso (`agentes.eventos`) mostra **um caso**. O Langfuse mostra o **sistema**:
latência, custo e erros por agente, ao longo do tempo, e é a base para as avaliações contínuas.

## Por que Langfuse local, e não um SaaS

O tracing da OpenAI está desligado por decisão de LGPD ([03-guardrails-lgpd.md](03-guardrails-lgpd.md)).
Mandar os traces para outro SaaS (LangSmith, Langfuse Cloud) desfaria essa decisão. Por isso:

| Garantia | Como |
|---|---|
| Nada sai da máquina | `observabilidade.configuracao()` só aceita `localhost`, `127.0.0.1` ou `langfuse-web`. Sem endereço, não liga (o SDK mandaria para a nuvem por padrão). |
| Nada vai para a OpenAI | o processador do Langfuse **substitui** o exportador padrão do Agents SDK (`exclusive_processor=True`) |
| Dado pessoal não entra | os atributos de conteúdo dos spans (prompts, respostas, argumentos e resultados de ferramentas) passam por `pii.redigir` antes de ser exportados (`lgpd.redigido = true` no span) |
| Portas fechadas | Langfuse em `127.0.0.1:3000`, demais serviços sem porta no host, telemetria do Langfuse desligada |
| Acesso único | usuário criado na primeira subida, cadastro novo desligado |
| Opcional | sem as chaves, ou com `FIAP_LANGFUSE=0`, nenhum trace é gerado e o projeto roda igual |

## Como subir

```powershell
.venv\Scripts\python scripts\configurar_langfuse.py      # gera chaves e senhas no .env (só as que faltam)
docker compose --profile langfuse up -d                   # Langfuse + Postgres, ClickHouse, Redis e MinIO dele
docker compose up -d --build api                          # a API passa a enviar traces
.venv\Scripts\python scripts\configurar_langfuse.py --precos   # preços dos modelos (com o Langfuse no ar)
```

O `--precos` é necessário porque a tabela que vem com o Langfuse não tem o `gpt-4.1-mini`. Os preços
saem de `olist_agents/config.py`, os mesmos do orçamento, então o custo no Langfuse bate com o de
`agentes.execucoes`. Token em cache é cobrado como entrada normal nos dois (estimativa conservadora).

Abra http://localhost:3000. O usuário e a senha estão no `.env` (`LANGFUSE_INIT_USER_EMAIL` e
`LANGFUSE_INIT_USER_PASSWORD`). A primeira subida leva 1 a 2 minutos (migrações do banco).

Parar só o Langfuse: `docker compose --profile langfuse stop langfuse-web langfuse-worker langfuse-clickhouse langfuse-minio langfuse-redis langfuse-postgres`.

## Como ler

Guia ilustrado, com as telas reais e um caso de exemplo: [manual-langfuse.pdf](manual-langfuse.pdf).


| No Langfuse | No projeto |
|---|---|
| **Session** | um caso (`group_id` = id do caso) |
| **Trace** | uma execução de agente (`J1`, `E2`, `Guardrail de escopo`...), com `execucao_id`, `modo`, `tentativa` e `modelo` nos metadados |
| **Primeiro item do trace** | a entrada do agente e a decisão final (saída estruturada), já redigidas |
| **Version** | a versão do prompt: 8 primeiros caracteres do SHA-256 de persona + prompt do modo. Muda a cada edição do `.md` |
| **Especialista delegado** | dentro do trace do Executivo, com entrada, saída, versão própria e `delegado_por` |
| **Span de agente** | o agente rodando; na delegação do Executivo, o especialista aparece aninhado dentro dele |
| **Generation** | uma chamada ao modelo: prompt, resposta, tokens, latência |
| **Span de ferramenta** | uma chamada de ferramenta, com argumentos (inclusive a `intencao`) e resultado |
| **Span de guardrail** | o guardrail de entrada ou de saída e se ele disparou |

Uma autocorreção aparece como **dois traces** do mesmo caso, com `tentativa` 1 e 2.

Bons primeiros filtros: traces por nome do agente, ordenados por latência; e traces com `tentativa = 2`
(as respostas que os guardrails recusaram na primeira vez).

## O que o Langfuse não substitui

- A **auditoria oficial** continua no banco (`agentes.eventos`, `agentes.execucoes`, `agentes.aprovacoes`).
  O Langfuse é ferramenta de engenharia, não registro de decisão.
- O **orçamento** continua sendo controlado pelo `FIAP_BUDGET_USD` no runtime.

## Comparar versões de prompt

Na tela Tracing, filtre por **Version** ou adicione a coluna. Ao mudar um prompt, os traces novos
ganham outra versão: compare latência, custo e recusas de guardrail entre as duas. A versão também fica
no evento `execucao.custo` do registro de casos (`prompt_versao`).

## Próximos passos

1. Datasets do Langfuse com o red team e a amostra J1, rodados como experimentos.
2. Painel de métricas: taxa de recusa por guardrail, sucesso da autocorreção, % para pessoa, custo e p95 por agente.
3. Um agente de QA que lê esses dados e propõe casos de teste novos (uma pessoa aprova).
