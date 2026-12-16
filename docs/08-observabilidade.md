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

## Filtrar por etiqueta

Todo trace leva **User** (quem abriu o caso) e **Tags** no formato `chave:valor`. Em
Tracing → Filters → **Trace Tags**, combine as que quiser:

| Tag | Valores | Pergunta que responde |
|---|---|---|
| `agente:` | `qa`, `jornada`, `logistico`, `executivo`, `guardrail` | quem rodou? |
| `area:` | `engenharia`, `operacao`, `governanca` | cuida do sistema, do negócio ou das regras? |
| `etapa:` | `j1`, `l3`, `e2`, `revisao`… | qual modo do agente? |
| `caso:` | `avaliacao`, `pedido`, `pergunta`, `engenharia`… | que tipo de caso? |
| `origem:` | `real`, `experimento` | operação ou teste do `evals/`? |

Exemplo: tudo o que o Agente de QA fez = `agente:qa`. Só a operação de verdade = `origem:real`.
Traces antigos (antes de 16/12) não têm etiquetas. Casos de experimento (`avaliacao-automatica`)
ficam no registro, mas fora da fila de Decisões do painel.

## Comparar versões de prompt

Na tela Tracing, filtre por **Version** ou adicione a coluna. Ao mudar um prompt, os traces novos
ganham outra versão: compare latência, custo e recusas de guardrail entre as duas. A versão também fica
no evento `execucao.custo` do registro de casos (`prompt_versao`).

## Régua: datasets e experimentos

A régua é o que permite dizer se uma mudança melhorou ou piorou o agente. Ela fica no Langfuse:

```bash
python evals/experimentos.py sincronizar                # datasets olist-red-team e olist-j1-amostra (grátis)
python evals/experimentos.py red-team                   # guardrail de entrada, só regras (grátis)
python evals/experimentos.py j1 --limite 50 --confirm   # J1 de verdade, ~US$ 0,40
```

Cada rodada vira um experimento com o nome da versão do prompt. Em **Datasets → olist-j1-amostra →
Experiments**, as rodadas aparecem lado a lado, e cada linha abre o trace completo dos agentes.

| Nota (score) | Onde | O que mede |
|---|---|---|
| `guardrail_saida_aprovou` | todo trace de agente | a saída passou nos guardrails |
| `autocorrecao_funcionou` | trace da 2ª tentativa | a correção após a recusa foi aprovada |
| `para_pessoa` | experimento J1 | o caso foi para decisão humana |
| `guardrail_recusou`, `concluiu_sem_erro` | experimento J1 | recusas e falhas por caso |
| `concorda_heuristica` | experimento J1 | referência fraca (palavras-chave), não é gabarito |
| `motivo_correto` | experimento J1 | só quando `rotulo_humano` estiver preenchido na amostra |
| `custo_usd`, `latencia_s` | experimento J1 | por caso; a rodada mostra total e mediana |
| `guardrail_acertou` | experimento red team | bloqueou o que devia e deixou passar o legítimo |

Rotular à mão a coluna `rotulo_humano` de `evals/j1_amostra.csv` (e rodar `sincronizar`) transforma a
régua de "concorda com a heurística" em acurácia de verdade.

## Próximos passos

1. Painel de métricas: taxa de recusa por guardrail, sucesso da autocorreção, % para pessoa, custo e p95 por agente.
2. Agentes de engenharia que usam essa régua: o de QA já existe ([docs/09](09-agentes-de-engenharia.md)).
