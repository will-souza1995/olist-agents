# Arquitetura

## Visão em uma frase

**As regras decidem quando agir; os agentes decidem como agir; as pessoas decidem o que tem consequência.**
O protótipo segue a divisão do relatório da Fase 2: o score de risco e a triagem são regras
determinísticas, os agentes LLM fazem o julgamento (classificar, conferir, redigir, investigar),
e penalidades, compensações acima do limite e divergências vão para uma fila de supervisão humana.

## Fluxo dos dados (de onde vem cada número)

```mermaid
flowchart LR
  zip[archive.zip Kaggle Olist<br/>9 CSVs, 2016–2018] -->|pipeline/ ingestão auditada| raw[(olist_db.raw<br/>texto fiel ao CSV)]
  raw -->|transformação + checagens| stg[(staging)]
  stg -->|promoção versionada| cur[(curated)]
  cur -->|database/001 views| ag[(olist_db.agentes<br/>pedidos · itens · avaliacoes<br/>entregas materializada)]
  ag -->|indexar_conhecimento.py<br/>PII redigida| kn[(olist_db.conhecimento<br/>pgvector + full-text)]
  pol[políticas .md<br/>propostas simuladas] --> kn
  ag -->|role olist_analytics_ro<br/>só SELECT, read-only| tools[Ferramentas dos agentes]
  kn --> tools
  tools --> agents[Agentes LLM]
  agents -->|role olist_ops_runtime| ops[(olist_ops.agentes<br/>casos · eventos append-only<br/>execuções · contatos · aprovações)]
```

| Camada | Onde | Quem escreve | Observação |
|---|---|---|---|
| Fonte | `pipeline/data/raw/archive.zip` | ninguém (imutável) | dataset público Olist/Kaggle |
| raw → staging → curated | `olist_db` | `pipeline/` (Fase 2, reaproveitado) | 117 testes; ledger de migrações |
| Views dos agentes | `olist_db.agentes` | `scripts/setup_db.py` (admin, uma vez) | os agentes só enxergam estas views |
| Conhecimento (RAG) | `olist_db.conhecimento` | `scripts/indexar_conhecimento.py` | políticas + 14.288 avaliações negativas redigidas |
| Registro de casos | `olist_ops.agentes` | API com role de runtime (sem DDL) | eventos não podem ser alterados (trigger) |

A base é **histórica**. Os casos de pedido são **simulações**: o sistema "volta no tempo" até o dia
seguinte ao limite de postagem (`as_of`) e esconde dos agentes as datas posteriores. Ao final,
mostra o que de fato aconteceu (`simulacao.desfecho_historico`) para comparar com a decisão.

## Agentes e casos de uso

```mermaid
flowchart TB
  subgraph Regras determinísticas
    T[Triagem: nota 1–3 abre caso J1]
    S[Score de risco<br/>4 critérios, Evidência 7]
  end
  subgraph Agentes LLM
    J[Agente da Jornada<br/>J1 avaliação · J2 aviso · analista]
    L[Agente Logístico<br/>L1 seller · L2 transporte · analista]
    E[Agente Executivo<br/>E2 pergunta · E1 resumo]
  end
  H[Supervisão humana<br/>CX · Gestor de contas]
  T --> J
  S -->|médio/alto| L
  L -->|atraso provável: delega| J
  E -->|consultar_agente_logistico| L
  E -->|consultar_agente_jornada| J
  J -->|divergência, jurídico, > R$ 20| H
  L -->|3 acionamentos em 30 dias| H
```

| Caso | Disparo (regra) | Agente | O agente decide | Saída |
|---|---|---|---|---|
| **J1** | avaliação nota 1–3 | Jornada | motivo, divergência, caminho, resposta | `SaidaAvaliacao` |
| **L1** | passou do limite de postagem e score ≥ médio | Logístico | aguardar, mensagem ao seller ou escalar | `SaidaSeller` |
| **L2 → J2** | pessoa avança a simulação para o transporte | Logístico → Jornada | atraso provável e nova previsão → aviso ≤ 400 caracteres | `SaidaTransporte`, `SaidaAviso` |
| **E2** | pergunta da diretoria | Executivo (orquestra) | plano, a quem delegar, resposta ≤ 5 frases | `SaidaExecutivo` |
| **E1** | pedido de resumo | Executivo | 3 prioridades com fato, causa, ação, quem decide | `SaidaResumo` |

## Padrão de execução: ReAct auditável

Cada agente roda no **OpenAI Agents SDK** (`Runner.run`) com ferramentas Python (`function_tool`
com esquema estrito). O ciclo é ReAct:

1. **Pensar:** toda ferramenta exige o parâmetro `intencao`, em que o agente declara por que vai chamá-la.
   É isso que aparece como "Pensar" na linha do tempo. O raciocínio privado do modelo **não** é guardado.
2. **Agir:** o agente chama a ferramenta. O decorador `runtime.ferramenta` faz quatro coisas:
   - valida o escopo (um caso J1 só consulta o próprio pedido);
   - limita o número de chamadas e o tempo;
   - registra `ferramenta.chamada`;
   - devolve erros seguros, sem detalhes internos.
3. **Observar:** o resultado volta ao modelo e é registrado como `ferramenta.resultado`.
4. **Responder:** a saída é estruturada (Pydantic). Os guardrails de saída conferem a resposta. Se ela for
   recusada, o agente recebe os motivos e tem **uma** chance de se corrigir. Se falhar de novo, o caso vai para uma pessoa.

O Executivo é um **orquestrador**: suas ferramentas `consultar_agente_logistico` e
`consultar_agente_jornada` rodam o especialista (modo analista) com o mesmo contexto e a mesma
auditoria. Por isso a linha do tempo mostra a delegação e as ferramentas que o especialista chamou.

## Componentes

| Pasta | Conteúdo |
|---|---|
| `olist_agents/agentes/<agente>/` | `persona.md` + um `.md` por modo (prompts versionados) e a montagem do agente |
| `olist_agents/ferramentas.py` | ferramentas de caso (pedido, avaliação, histórico, score, política) e analíticas |
| `olist_agents/guardrails.py` | validadores determinísticos, guardrail numérico, guardrail de entrada + classificador de escopo |
| `olist_agents/pii.py` | redação de dados pessoais e detecção de injeção |
| `olist_agents/runtime.py` | decorador de ferramentas, hooks da linha do tempo, orçamento, autocorreção |
| `olist_agents/fluxos.py` | orquestração por regras: abre casos, roda agentes, registra contatos e escalonamentos |
| `olist_agents/api.py` | FastAPI (execução em segundo plano + polling de eventos) |
| `web/` | interface React: painel, casos ao vivo, supervisão humana, fichas, custos |
| `evals/` | amostra rotulável J1, perguntas E2 com gabarito, red team, runner |
| `pipeline/` | pipeline de dados da Fase 2 (reaproveitado, com testes) |

## Execução local

`docker compose up -d --build postgres api web` sobe:
- o Postgres 18 com pgvector, no mesmo volume do projeto anterior;
- a API em `127.0.0.1:8000`;
- a interface em `127.0.0.1:8080`.

Nada é exposto fora da máquina. Veja o [README](../README.md).
