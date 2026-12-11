# Olist Agents FIAP — protótipo multiagente (Tech Challenge, Fase 3)

Três agentes de IA atuam sobre a operação histórica da Olist (2016–2018), sobre um caso concreto de
cada vez, com supervisão humana:
- **Agente da Jornada do Cliente**;
- **Agente Logístico**;
- **Agente Executivo**, que orquestra os outros dois.

O desenho segue o relatório da Fase 2: as regras disparam (score de risco e triagem), os agentes
julgam e agem, e as decisões com consequência ficam com pessoas.

| Técnica | Onde está |
|---|---|
| **Multiagente / orquestração** | o Executivo delega a especialistas (`consultar_agente_*`); o Logístico entrega o aviso ao Agente da Jornada (L2 → J2) |
| **ReAct** | ciclo Pensar (intenção declarada) → Agir (ferramenta) → Observar, auditado evento a evento |
| **Tools / function calling** | 17 ferramentas com esquema estrito, escopo por caso, somente leitura |
| **RAG** | pgvector + full-text sobre políticas e 14.288 reclamações redigidas ([docs/04-rag.md](docs/04-rag.md)) |
| **Guardrails** | entrada (regras + classificador nano), saída (políticas + guardrail numérico), autocorreção, fila humana ([docs/03](docs/03-guardrails-lgpd.md)) |
| **Saída estruturada** | Pydantic por modo; formatos nas [fichas](docs/02-agentes.md) |
| **Avaliação** | testes com modelo roteirizado, red team, amostra rotulável, gabarito numérico ([docs/05](docs/05-avaliacao.md)) |

Stack:
- Python 3.13, OpenAI Agents SDK 0.22, FastAPI;
- PostgreSQL 18 + pgvector;
- React/Vite;
- Docker Compose.

## Como rodar

Pré-requisitos: Docker e o volume `postgres_data` com a carga Olist, vindo do projeto anterior (ou rode o `pipeline/`).

```bash
cp .env.example .env                       # preencha senhas; a OPENAI_API_KEY é opcional para navegar
docker compose up -d --build postgres api web
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # para scripts e testes
python scripts/setup_db.py --confirm       # views dos agentes, pgvector e registro de casos (idempotente)
python scripts/indexar_conhecimento.py --confirm --sem-embeddings      # RAG textual (grátis)
python scripts/indexar_conhecimento.py --confirm                        # + embeddings (~US$ 0,01)
```

- Interface: http://127.0.0.1:8080
- API: http://127.0.0.1:8000/docs

## Testes e avaliação

```bash
.venv/Scripts/python -m unittest discover -s tests -t .                 # 32 testes, sem banco e sem custo
cd pipeline && ../.venv/Scripts/python -m unittest discover -s tests -t .   # 117 testes do pipeline
python evals/rodar.py red-team                                         # grátis
python evals/rodar.py j1 --limite 50            # mostra a estimativa; adicione --confirm para rodar
python evals/rodar.py e2 --confirm
```

## Custos

Cada execução registra tokens e custo estimado (`agentes.execucoes`). `FIAP_BUDGET_USD` (padrão
US$ 3) bloqueia novas execuções ao ser atingido. Estimativas por caso:
- J1: cerca de US$ 0,008;
- E2: cerca de US$ 0,035.

## Estrutura

```
olist_agents/          pacote dos agentes
  agentes/<agente>/    persona.md + prompts por modo (J1, J2, L1, L2, E1, E2, analista)
  conhecimento/        políticas (RAG) e embeddings
  ferramentas.py       ferramentas dos agentes      guardrails.py  guardrails
  fluxos.py            orquestração por regras      runtime.py     ReAct auditável, orçamento
  api.py               FastAPI                      pii.py         LGPD
database/              SQL das views dos agentes e do registro de casos
pipeline/              pipeline de dados da Fase 2 (raw → staging → curated), com testes
web/                   interface React
evals/                 amostra J1, perguntas E2, red team, runner e resultados
scripts/               setup do banco, indexação, exportação de execuções, fichas
docs/                  arquitetura, agentes, guardrails/LGPD, RAG, avaliação, roteiro da demo
```

## Avisos

- Dados históricos e públicos (Olist/Kaggle). Não é tempo real.
- Casos de pedido são **simulações** sobre datas reais.
- Políticas de compensação e acionamento são **propostas da consultoria (simuladas)**, não políticas oficiais da Olist.
- Nenhuma mensagem é enviada: todas ficam registradas com canal `simulado`.
