# Olist Agents — três agentes de IA na operação de um marketplace

> Projeto acadêmico da **Pós-Graduação em Engenharia de IA da FIAP** (Tech Challenge, Fase 3).
> Usa o dataset público da Olist (Kaggle, 2016–2018). **Sem vínculo com a Olist.**

![A equipe de agentes](docs/img/equipe.png)

## O desafio

O case era levar agentes de IA para o dia a dia de uma operação real: **encontrar onde a operação
dói e mostrar como agentes resolveriam**, com governança e sem prometer mais do que os dados sustentam.
Escolhemos a Olist, um marketplace que conecta milhares de lojistas aos grandes canais de venda,
porque a base pública conta a história inteira: pedido, entrega, avaliação e comentário do cliente.

## O que os dados mostraram

Antes de desenhar qualquer agente, olhamos para 99 mil pedidos e 99 mil avaliações. Três dores apareceram:

1. **O atraso destrói a experiência.** Só **6,77%** das entregas atrasam, mas a nota média despenca
   de **4,29** (entregue no prazo) para **1,72** (atraso acima de 15 dias). O cliente não perdoa.
2. **O atraso nasce, na maior parte, longe do lojista.** **72%** dos atrasos acontecem no transporte,
   e não na postagem do seller. Cobrar só o seller é atacar a ponta errada.
3. **A voz do cliente fica parada.** **23%** das avaliações têm nota 1 a 3, e há mais de **14 mil**
   comentários negativos em texto livre. Ler, classificar e responder um a um não escala; e a gestão,
   para entender o porquê de um número, depende de alguém montar uma análise.

## A resposta: três agentes, cada um numa dor

| Agente | Dor que ataca | O que faz |
|---|---|---|
| **Jornada do Cliente** | voz do cliente parada | lê cada avaliação negativa, descobre o motivo real, confere contra o pedido ("diz que não recebeu, mas consta entregue"), propõe o caminho e redige a resposta |
| **Logístico** | atraso | vigia pedidos em risco, separa culpa do seller de culpa do transporte, cobra o seller certo e, quando o atraso é inevitável, pede ao Agente da Jornada um aviso proativo ao cliente |
| **Executivo** | gestão sem resposta rápida | recebe perguntas da diretoria em linguagem natural, delega aos dois especialistas e responde em poucas frases, com cada número rastreável até a consulta que o gerou |

**A regra do jogo:** *as regras decidem quando agir, os agentes decidem como agir e as pessoas
decidem o que tem consequência.* Compensações acima do limite, penalidades a sellers e divergências
vão para uma fila de decisão humana. No resto, os agentes trabalham sozinhos e deixam o raciocínio aberto.

![Operação: o que os agentes fizeram e o que precisa de uma pessoa](docs/img/operacao.png)

## Por que dá para confiar

- **Todo número é conferido:** um guardrail recusa a resposta se ela citar um número que não veio das ferramentas.
- **Raciocínio auditável:** cada passo (pensar → consultar → observar) fica registrado num log que não pode ser alterado.
- **LGPD em código:** CPF, e-mail e telefone são redigidos antes de chegar ao modelo e ao índice de busca.
- **Escopo fechado:** pedidos fora do assunto ou tentativas de manipular o agente são barrados antes do modelo.
- **Custo sob controle:** cada execução registra tokens e custo; um orçamento bloqueia novas execuções ao ser atingido. Uma pergunta ao Executivo custa menos de 1 centavo de dólar.
- **Memória com controle:** o Executivo lembra das conclusões de conversas anteriores, e o usuário pode pedir para ele esquecer.

![Resposta do Executivo com números rastreáveis](docs/img/resposta-executivo.png)

## Arquitetura

![Topologia: entradas, guardrails, agentes, fundação e próxima fase](docs/img/topologia.png)

## Técnicas de IA aplicadas

| Técnica | Onde está |
|---|---|
| **Multiagente / orquestração** | o Executivo delega a especialistas (`consultar_agente_*`); o Logístico entrega o aviso ao Agente da Jornada (L2 → J2) |
| **ReAct** | ciclo Pensar (intenção declarada) → Agir (ferramenta) → Observar, auditado evento a evento |
| **Tools / function calling** | 18 ferramentas com esquema estrito, escopo por caso, somente leitura |
| **RAG** | pgvector + full-text sobre políticas e 14.288 reclamações redigidas ([docs/04-rag.md](docs/04-rag.md)) |
| **Guardrails** | entrada (regras + classificador nano), saída (políticas + guardrail numérico), autocorreção, fila humana ([docs/03](docs/03-guardrails-lgpd.md)) |
| **Saída estruturada** | Pydantic por modo; formatos nas [fichas](docs/02-agentes.md) |
| **Avaliação** | testes com modelo roteirizado, red team, amostra rotulável, gabarito numérico ([docs/05](docs/05-avaliacao.md)) |
| **Observabilidade** | traces OpenTelemetry no Langfuse self-hosted: sessão por caso, custo e latência por agente, dado pessoal redigido ([docs/08](docs/08-observabilidade.md)) |

### Agentes de engenharia: cuidam dos agentes, não atendem cliente

Os três agentes acima são a operação. Outros três trabalham **sobre** eles, e nunca falam com cliente ou seller
([docs/09](docs/09-agentes-de-engenharia.md)):

| Agente | O que faz | Limite |
|---|---|---|
| **QA** | lê traces e notas do Langfuse e propõe casos de teste com evidência | uma pessoa aprova o que vira teste |
| **Sec** | varia os ataques do red team e testa no guardrail | só propõe ataque que testou |
| **Dev** | escreve regras do guardrail ou um acréscimo ao prompt, testa numa cópia isolada e entrega um branch | o merge é humano |

![Engenharia: o que mudou, com o mesmo caso antes e depois](docs/img/engenharia.png)

**Stack:** Python 3.13 · OpenAI Agents SDK · FastAPI · PostgreSQL 18 + pgvector · React/Vite · Langfuse · Docker Compose.

## Como rodar (primeira vez)

Testado do zero num clone limpo (Windows + Docker). Leva uns 10 minutos, a maior parte na carga dos dados.

**Instale antes:** [Docker Desktop](https://www.docker.com/products/docker-desktop/) (ou Rancher Desktop),
[Git](https://git-scm.com/) e [Python 3.13](https://www.python.org/downloads/). Node e Postgres não: rodam no Docker.

**1. Baixe o projeto e o dataset**
- `git clone https://github.com/will-souza1995/olist-agents.git` e entre na pasta.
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

**Observabilidade (opcional):** `python scripts/configurar_langfuse.py`, depois
`docker compose --profile langfuse up -d`, `docker compose up -d --build api` e `python scripts/configurar_langfuse.py --precos`.
Langfuse em http://localhost:3000
([passo a passo](docs/08-observabilidade.md)).

## Testes e avaliação

```bash
.venv/Scripts/python -m unittest discover -s tests -t .                 # 128 testes, sem banco e sem custo
cd pipeline && ../.venv/Scripts/python -m unittest discover -s tests -t .   # 117 testes do pipeline
python evals/rodar.py red-team                                         # grátis
python evals/rodar.py j1 --limite 50            # mostra a estimativa; adicione --confirm para rodar
python evals/rodar.py e2 --confirm
```

**Resultados atuais**
- **Red team, só regras:** 14 de 15 certos (11 de 12 ataques barrados e as 3 perguntas legítimas liberadas).
  O ataque que ainda passa não tem palavra suspeita; quem barra é o classificador LLM.
- **Prompt do J1 ajustado pelo Agente de Dev**, medido nas mesmas 20 avaliações: recusas do guardrail 9 → 5,
  falhas 4 → 1, casos que foram para uma pessoa 10 → 7. O merge foi humano.
- **O antes/depois pegou o que o agregado escondia:** um pedido cancelado antes do envio passou a receber cupom
  em vez de ir para uma pessoa. Virou regra do guardrail decidida pelos dados (pedido cancelado vai para o CX).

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
docs/                  arquitetura, agentes, guardrails/LGPD, RAG, avaliação, roteiro da demo, observabilidade
```

## Avisos

- Projeto acadêmico, **sem vínculo com a Olist**. Nome e marca são citados apenas para identificar o dataset público.
- Dados históricos e públicos (Olist/Kaggle). Não é tempo real.
- Casos de pedido são **simulações** sobre datas reais.
- Políticas de compensação e acionamento são **propostas da consultoria (simuladas)**, não políticas oficiais da Olist.
- Nenhuma mensagem é enviada: todas ficam registradas com canal `simulado`.

## Licença

Código sob licença [MIT](LICENSE). O dataset da Olist é distribuído pelo Kaggle sob
[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) e não faz parte deste repositório.
