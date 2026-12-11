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

## Como rodar (primeira vez)

Testado do zero num clone limpo (Windows + Docker). Leva uns 10 minutos, a maior parte na carga dos dados.

**Instale antes:** [Docker Desktop](https://www.docker.com/products/docker-desktop/) (ou Rancher Desktop),
[Git](https://git-scm.com/) e [Python 3.13](https://www.python.org/downloads/). Node e Postgres não: rodam no Docker.

**1. Baixe o projeto e o dataset**
- `git clone <url-do-repositório>` e entre na pasta.
- Baixe o dataset público da Olist no Kaggle
  ([Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce))
  e salve o ZIP, sem descompactar, como `pipeline/data/raw/archive.zip`.

**2. Crie o `.env`**
- Copie `.env.example` para `.env`.
- Preencha `POSTGRES_USER` (ex.: `olist_admin`) e invente senhas para `POSTGRES_PASSWORD`,
  `OLIST_ANALYTICS_PASSWORD`, `olist_ops_runtime` e `olist_ops_migrator`.
- `OPENAI_API_KEY` é opcional: sem ela dá para navegar, mas os agentes não rodam.
  Use uma chave sua (ou uma do grupo com limite de gasto) e **nunca** a coloque no Git ou em mensagens.

**3. Rode (PowerShell, na pasta do projeto)**

```powershell
docker volume create postgres_data                 # volume do banco (só na primeira vez)
docker compose up -d postgres                      # sobe o Postgres
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python scripts\primeira_instalacao.py --confirm   # roles, carga, pipeline, views, RAG
docker compose up -d --build api web               # API e interface
```

- Interface: http://127.0.0.1:8080
- API: http://127.0.0.1:8000/docs
- No macOS/Linux, troque `.venv\Scripts\python` por `.venv/bin/python`.

O `primeira_instalacao.py` pode ser rodado de novo sem estragar nada: ele pula o que já estiver pronto.
Embeddings do RAG (opcional, ~US$ 0,01): `python scripts/indexar_conhecimento.py --confirm`.

**Já usa 5432/8000/8080?** Defina `DB_PORT`, `API_PORT` e `WEB_PORT` no `.env`.

**Dia a dia:** `docker compose up -d postgres api web` para subir e `docker compose stop` para parar.
O banco fica no volume `postgres_data` e não é apagado nem por `docker compose down -v`.

## Testes e avaliação

```bash
.venv/Scripts/python -m unittest discover -s tests -t .                 # 66 testes, sem banco e sem custo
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
database/              SQL das views dos agentes, do registro de casos e das conversas (001–004)
pipeline/              pipeline de dados da Fase 2 (raw → staging → curated), com testes
web/                   interface React
evals/                 amostra J1, perguntas E2, red team, runner e resultados
scripts/               primeira instalação, setup do banco, indexação, exportação de execuções, fichas
docs/                  arquitetura, agentes, guardrails/LGPD, RAG, avaliação, roteiro da demo
```

## Avisos

- Dados históricos e públicos (Olist/Kaggle). Não é tempo real.
- Casos de pedido são **simulações** sobre datas reais.
- Políticas de compensação e acionamento são **propostas da consultoria (simuladas)**, não políticas oficiais da Olist.
- Nenhuma mensagem é enviada: todas ficam registradas com canal `simulado`.
