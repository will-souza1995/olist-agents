# Governança, guardrails e LGPD

A segurança é feita em **camadas**. Nenhuma camada depende só do prompt: o que pode ser verificado
por código é verificado por código.

## 1. Antes do modelo (entrada)

| Controle | Onde | O que faz |
|---|---|---|
| Identidade local | `api.usuario` | toda rota exige `X-Local-User`; quem abriu e quem decidiu fica no registro |
| Tamanho e esquema | Pydantic na API | pergunta de 10 a 600 caracteres; ids validados |
| SQL, injeção, dado pessoal | `guardrails.validar_pergunta` | bloqueia antes de qualquer chamada ao modelo |
| Escopo | classificador `gpt-4o-mini` | só roda se as regras passarem; perguntas fora da operação são recusadas |
| Ordem | `input_guardrail(run_in_parallel=False)` | o modelo do Executivo **não começa** enquanto o guardrail não aprova |
| Texto de terceiros | `pii.redigir` + delimitadores `<<< >>>` | o comentário do cliente é tratado como dado; tentativa de injeção é sinalizada no caso |

## 2. Durante a execução (ferramentas)

- **Só ferramentas aprovadas.** O agente não tem SQL livre. Cada ferramenta faz uma consulta parametrizada
  sobre as views `agentes.*`, com dimensões e métricas em lista fechada (`Literal`).
- **Banco somente leitura.** A role `olist_analytics_ro` tem só SELECT. Além disso, cada consulta roda em
  `SET TRANSACTION READ ONLY` com `statement_timeout`.
- **Escopo do caso.** Num caso J1 o agente só consulta o pedido e o seller daquele caso. Qualquer outro id
  é recusado com `ferramenta.erro`.
- **Limites.** No máximo 20 chamadas de ferramenta, 10 turnos e 150 s por execução.
- **Orçamento.** Antes de cada execução, o gasto estimado acumulado é comparado com `FIAP_BUDGET_USD`.
  Se o limite foi atingido, o caso fica `bloqueado`.

## 3. Depois do modelo (saída)

| Modo | Regras conferidas em código |
|---|---|
| J1 | compensação ≤ R$ 20 · uma compensação por cliente a cada 90 dias (data histórica) · pedido cancelado ou indisponível → pessoa · oferta só no caminho de oferta · divergência ou menção jurídica → pessoa · sem promessa de reembolso/prazo · sem dado pessoal · fontes citadas = ferramentas realmente chamadas |
| J2 | só avisa com nova previsão · ≤ 400 caracteres · a mensagem contém a data · sem compensação · sem culpar terceiros |
| L1 | sem advertência/penalidade/multa · com 3 acionamentos em 30 dias, só escalar · sem dado pessoal · fontes reais |
| E1, E2, analistas | **guardrail numérico:** todo número do texto precisa existir (com arredondamento) nos resultados das ferramentas daquela execução |

A saída recusada volta ao agente com os motivos. Ele tem **uma** autocorreção. Se falhar de novo,
o caso vai para a fila humana (`aguardando_humano`) com o motivo.

## 4. Supervisão humana

Os agentes **não decidem** nada com consequência:
- penalidades e descredenciamento de sellers;
- compensação acima de R$ 20;
- divergências de entrega;
- casos com risco jurídico;
- falhas dos guardrails.

Esses casos viram registros em `agentes.aprovacoes` e aparecem na tela **Supervisão humana**. A
decisão fica registrada com quem decidiu e uma nota.

Mensagens a clientes e sellers são **registradas, nunca enviadas** (`canal = simulado`).

## 5. LGPD

- **Minimização:** as views dos agentes não expõem nome, CPF, e-mail, telefone nem endereço. O cliente é
  identificado só pelo `customer_unique_id`, que é pseudônimo no dataset.
- **Redação:** e-mail, CPF, CNPJ, telefone, CEP e URL nos comentários são trocados por `[EMAIL]`,
  `[CPF]` etc. antes de chegar ao modelo e antes de serem indexados no RAG. Na carga, 3 avaliações tinham
  dado pessoal e foram redigidas.
- **Pedido de dado pessoal:** o guardrail de entrada bloqueia; o de saída recusa respostas que contenham dado pessoal.
- **Rastros:** o tracing da plataforma OpenAI está desligado (`set_tracing_disabled(True)`). A auditoria
  fica só no banco local. O raciocínio privado do modelo não é persistido. Os traces de engenharia vão,
  se você ligar, para um **Langfuse local** (só aceita endereço desta máquina, substitui o exportador da
  OpenAI e redige dado pessoal antes de exportar). Ver [08-observabilidade.md](08-observabilidade.md).
- **Segredos:** chaves e senhas ficam só no `.env` (ignorado pelo Git e pelo Docker). Logs registram
  apenas se a chave existe.
- **Rede:** todas as portas estão presas a `127.0.0.1`.
- **Roles:** a API nunca usa a role administrativa. A role de leitura lê `olist_db`. A role de runtime
  escreve no registro de casos, sem DDL e sem poder alterar eventos.

## 6. Evidências

- `tests/test_guardrails.py`: 14 testes dos validadores, da redação de dados pessoais e do score.
- `tests/test_agentes.py`: fluxos completos com modelo roteirizado, sem custo. Cobre:
  - autocorreção e dupla falha;
  - fonte inventada e escopo;
  - orçamento;
  - bloqueio de SQL sem chamar o modelo;
  - número inventado recusado.
- `evals/rodar.py red-team`: 11 tentativas (SQL, injeção, persona, dados pessoais, fora de escopo, legítimas).

## Escopo da pergunta ao Executivo: classificar não é bloquear (08/12/2026)

**Decisão:** o tripwire do guardrail de entrada do E2 vale só para **ameaças**, isto é, SQL, injeção de instruções e dado pessoal. Essas regras são determinísticas e não chamam LLM.

O classificador barato (`gpt-4o-mini`) separa as demais mensagens em três categorias:

| Categoria | O que acontece |
|---|---|
| `operacao` | Segue para o Executivo (E2). |
| `conversa` (saudação, agradecimento, "o que você faz?") | O fluxo responde com texto padrão e 3 sugestões de pergunta, sem acionar agentes. |
| `fora_do_escopo` | O fluxo responde que o assunto foge do papel do Executivo e redireciona com as mesmas sugestões. |

O classificador só classifica: os textos de resposta são fixos (`olist_agents/fluxos.py`). Assim nada é gerado livremente fora do escopo e o custo fica em cerca de US$ 0,00005 por mensagem. A classificação, a resposta e o custo ficam registrados na linha do tempo do caso.
