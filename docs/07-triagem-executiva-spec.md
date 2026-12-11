# 07 · Especificação: triagem e delegação pelo Agente Executivo

> Status: **proposta para aprovação**. Nenhum código foi alterado.
> Data: 08/12/2026.

## 1. Objetivo

Hoje uma pessoa escolhe o item na interface e uma regra fixa manda o caso ao especialista. Nesta evolução, o **Agente Executivo passa a ser a porta de entrada inteligente**:

1. Os casos **chegam** por uma reprodução simulada de eventos históricos.
2. O Executivo recebe o caso, entende a natureza do problema, define a prioridade e **decide** qual especialista investiga.
3. O Backend **valida e executa** a delegação e registra tudo.
4. O especialista investiga e devolve evidências e resultado.
5. O Executivo **avalia o retorno** e decide: resolver, delegar de novo, encaminhar a uma pessoa ou encerrar.

**Divisão de papéis**

| Quem | Responsabilidade |
|---|---|
| **Backend** | Núcleo operacional: estado do caso, validação, execução, limites, orçamento e auditoria. Não decide o roteamento. |
| **Executivo** | Decide a triagem, a delegação e a governança do caso. |
| **Especialistas** | Investigam dentro do domínio deles. |
| **Pessoas** | Aprovam o que é sensível (compensação, penalidade, divergência). |

Fica para a segunda evolução: detecção de padrões entre casos.

## 2. Fluxo

```mermaid
sequenceDiagram
    autonumber
    participant R as Reprodutor histórico (Backend)
    participant B as Backend (orquestrador)
    participant E as Agente Executivo
    participant S as Especialista (Jornada ou Logístico)
    participant H as Pessoa (CX / Gestor)

    R->>B: evento histórico (data real) chega à simulação
    B->>B: cria Case (origem = reproducao_historica), status recebido
    B->>E: AgentExecution E0 · triagem
    E-->>B: decisão de triagem (natureza, prioridade, destino, objetivo, justificativa)
    B->>B: valida a delegação (competência, limites, orçamento, LGPD)
    alt delegação inválida
        B->>E: motivos da recusa (uma correção)
        E-->>B: nova decisão, ou escala para pessoa
    end
    B->>B: cria AgentRequest (Executivo → especialista)
    B->>S: AgentExecution do especialista
    S-->>B: AgentResponse (resultado + evidências), validada pelos guardrails
    B->>E: AgentExecution E3 · avaliação do retorno
    E-->>B: decisão: resolver | nova_delegacao | encaminhar_humano | encerrar_sem_acao
    alt encaminhar_humano
        B->>H: aprovação pendente
    end
    B->>B: Case concluído; tudo registrado em eventos append-only
```

**Limites do laço**

| Limite | Valor |
|---|---|
| Delegações por caso | no máximo 2 (a primeira e uma segunda opcional, decidida na avaliação) |
| Correção de delegação recusada | 1 |
| Retentativa técnica por execução | 1 |

Ao estourar um limite, o caso vai para uma pessoa ou fica como `falhou`. Ele nunca fica em laço.

## 3. Sem regra fixa de roteamento, mas com competências declaradas

O Executivo escolhe o destino. O Backend **não** decide para onde vai o caso. Ele só recusa delegações incoerentes, usando uma **matriz de competências** declarativa e versionada no repositório (`olist_agents/competencias.yaml`).

| Natureza (lista fechada) | Jornada do Cliente | Logístico |
|---|---|---|
| atraso_na_entrega | ✓ (comunicação com o cliente) | ✓ (causa operacional) |
| nao_recebimento | ✓ | ✓ |
| pedido_incompleto | ✓ | ✓ |
| defeito_ou_qualidade | ✓ | — |
| atendimento | ✓ | — |
| risco_de_postagem (seller) | — | ✓ |
| transporte | — | ✓ |
| outro | ✓ | ✓ |

Várias naturezas são cobertas pelos dois especialistas. Nesses casos a escolha é de fato do Executivo, que justifica por escrito.

Exemplo: numa reclamação de atraso, o Executivo pode mandar primeiro ao Logístico, para confirmar a causa, e depois à Jornada, para responder o cliente.

**A validação do Backend é estrutural, não de conteúdo.** Ela confere:
- se o destino existe e tem a natureza declarada entre as suas competências;
- se a solicitação está bem formada (objetivo, pergunta, referência ao caso);
- se a solicitação não contém dado pessoal;
- o limite de delegações e o orçamento.

Se a recusa se repetir depois da correção, o caso vai para uma pessoa. A recusa e os motivos ficam registrados.

## 4. Contratos

Os nomes `Case`, `AgentRequest`, `AgentExecution` e `AgentResponse` vêm dos contratos do projeto anterior (`Projeto Feito pelo GPT/src/operations/models.py`). Abaixo está como cada um se encaixa no registro atual (`database/002_olist_ops_casos.sql`).

A mudança proposta é **aditiva**: uma migração `003`, sem apagar tabelas nem dados.

### 4.1 Case → `agentes.casos` (já existe; ganha colunas)

| Campo | Novo? | Descrição |
|---|---|---|
| id, tipo, referencia, titulo, status, resultado, criado_em… | não | como hoje (`tipo` = natureza da entrada: avaliacao, pedido, pergunta, resumo) |
| `origem` | sim | `manual` · `reproducao_historica` · `pergunta_diretoria` |
| `data_historica` | sim | data real do evento no dataset (ex.: data da avaliação). Nunca é "agora" |
| `rodada_id` | sim | rodada de reprodução que trouxe o caso (nulo se manual) |
| `prioridade` | sim | alta · media · baixa, definida pelo Executivo na triagem |
| `natureza` | sim | natureza classificada pelo Executivo (lista da seção 3) |
| `responsavel_atual` | sim | executivo · jornada · logistico · humano:CX… |
| `versao` | sim | incrementa a cada mudança de status (controle otimista) |

**Status:** os valores novos se somam aos atuais. Os casos antigos continuam válidos.

```
recebido → em_triagem → delegado → em_investigacao → em_avaliacao → concluido
                                                                    ↘ aguardando_humano → concluido
falhou / bloqueado podem ocorrer em qualquer etapa (falha técnica ≠ decisão de negócio)
```

### 4.2 AgentRequest → `agentes.solicitacoes` (nova)

Esta tabela registra a decisão de delegação do Executivo, depois de validada pelo Backend.

| Campo | Descrição |
|---|---|
| id | `sol-…` |
| caso_id | FK do caso |
| solicitante | `executivo` (decisão autônoma) ou `humano:<id>` |
| destinatario | `jornada` · `logistico` |
| natureza, prioridade | o que o Executivo classificou |
| objetivo | o que o especialista deve entregar |
| pergunta | pergunta autocontida, sem dado pessoal |
| justificativa | por que este especialista, nas palavras do Executivo (intenção declarada, não raciocínio privado) |
| execucao_origem_id | a AgentExecution do Executivo que produziu esta decisão |
| ordem | 1 ou 2 (primeira ou segunda delegação do caso) |
| validacao | `{aprovada: bool, motivos: [...]}` resultado da validação estrutural |
| status | criada · recusada · em_execucao · respondida · falhou |
| criada_em | |

### 4.3 AgentExecution → `agentes.execucoes` (já existe; ganha colunas)

| Campo | Novo? | Descrição |
|---|---|---|
| id, agente, modelo, tokens, custo, status, erro… | não | como hoje |
| `solicitacao_id` | sim | qual AgentRequest esta execução atende (nulo para as execuções do próprio Executivo) |
| `modo` | sim | E0_triagem · E3_avaliacao · J1 · L1 · L2 · J2 · E1 · E2 |
| `tentativa` | sim | 1 ou 2 (retentativa técnica) |

Cada AgentRequest tem de 1 a 2 execuções; cada execução tem no máximo uma resposta.

### 4.4 AgentResponse → `agentes.respostas` (nova)

| Campo | Descrição |
|---|---|
| id | `resp-…` |
| solicitacao_id, execucao_id, caso_id | correlação completa |
| agente | quem respondeu |
| saida | JSON validado pelo schema do modo (ex.: `SaidaAvaliacao`) |
| evidencias | lista de `{ferramenta, evento_seq, referencia_de_dado, simulado}`, ligada aos eventos `ferramenta.resultado` da linha do tempo |
| status_tecnico | valida · recusada_pelo_guardrail |
| aceita | se é a resposta que o Executivo avaliou |
| criada_em | |

### 4.5 A avaliação do Executivo

A avaliação do retorno (E3) é ela mesma uma AgentExecution do Executivo, com saída estruturada:

| Campo | Descrição |
|---|---|
| evidencias_suficientes | bool |
| decisao | resolver · nova_delegacao · encaminhar_humano · encerrar_sem_acao |
| resumo, justificativa | texto curto |
| quem_decide | papel humano, quando há encaminhamento |
| proxima_solicitacao | preenchido só se `nova_delegacao` (vira a AgentRequest de ordem 2) |

**Guardrails:**
- números citados precisam ter fonte, como já é feito no E2;
- o Executivo não aprova compensação nem penalidade; isso sempre vira aprovação humana.

### 4.6 Eventos (auditoria)

`agentes.eventos` continua append-only, com trigger que bloqueia UPDATE e DELETE. A tabela ganha duas colunas de correlação, `solicitacao_id` e `execucao_id`, e passa a ter estes tipos de evento:

| Evento | Quem emite |
|---|---|
| `caso.recebido` (origem, data_historica, rodada) | Backend |
| `executivo.triagem` (natureza, prioridade, destino, justificativa) | Executivo |
| `delegacao.validada` / `delegacao.recusada` (motivos) | Backend |
| `delegacao.enviada` (solicitacao_id) | Backend |
| `especialista.respondeu` (resposta_id, evidências) | Backend |
| `executivo.avaliacao` (decisão, justificativa) | Executivo |
| `caso.concluido` / `caso.escalado` / `caso.falhou` | Backend |

Com isso dá para reconstruir, para qualquer caso, quem decidiu o quê, com base em quê, quanto custou e o que a pessoa aprovou.

## 5. Reprodução histórica: simulação claramente rotulada

**Como funciona**
- Uma **rodada** (`agentes.rodadas`) tem data inicial simulada, limite de casos, intervalo entre chegadas, status (rodando, pausada, concluida, interrompida), quem iniciou e custo acumulado.
- O relógio simulado avança pelos dados reais, na ordem em que aconteceram:
  - avaliação negativa: chega na data em que foi criada;
  - pedido em risco: chega no dia seguinte ao limite de postagem.
- O processamento é **um caso por vez**, para manter custo, legibilidade e demonstração sob controle.

**Controles**

| Controle | Comportamento |
|---|---|
| Iniciar | começa a rodada |
| Pausar e retomar | a pausa termina o caso atual e para antes do próximo |
| Limite por rodada | padrão 5, máximo 20 |
| Orçamento | conferido antes de cada caso |

**Sem enxergar o futuro.** As ferramentas dos agentes recebem uma `data_corte` igual à data simulada. Históricos de seller e de cliente passam a filtrar por essa data.

Isso é **trabalho novo**: hoje só a simulação de pedido respeita o corte. Por exemplo, `historico_do_seller` lê o histórico inteiro.

**Na interface, nunca como "tempo real"**
- Faixa fixa: "Reprodução de eventos históricos · relógio simulado em 14/03/2018 · nenhum destes eventos está acontecendo agora".
- Cada caso mostra duas datas, rotuladas: **data no histórico** e **processado em**.
- Vocabulário: "reprodução" e "chegada simulada". Nada de "ao vivo".
- Mensagens a cliente e seller continuam só registradas, nunca enviadas.

**Diagrama do caso:** Chegada (simulada) → Executivo · triagem → Delegação validada → Especialista → Executivo · avaliação → Desfecho / Pessoa. Se houver segunda delegação, o diagrama ganha um ramo.

## 6. O que muda no que já existe

| Hoje | Depois |
|---|---|
| Botão "Tratar com o agente" chama a Jornada direto | Abre caso `origem = manual` e passa **também** pelo Executivo (porta de entrada única) |
| Regra `regra.triagem` decide o agente | A regra só filtra a entrada (nota de 1 a 3, score de risco). Quem decide o agente é o Executivo |
| E2 (pergunta da diretoria) e E1 (resumo) | Sem mudança: já são do Executivo |
| Guardrails J1, L1 e J2, aprovação humana | Sem mudança |

## 7. Ponto de escopo para decisão separada

O pedido foi sinalizar, e não incorporar, caso a inclusão das avaliações negativas e do Agente Jornada mudasse o primeiro incremento. **Ela muda:**

| Referência | Primeiro incremento |
|---|---|
| Plano do projeto anterior (`MASTER-005-R1`) | **Logístico + Executivo**, investigação logística histórica. Jornada como expansão obrigatória posterior |
| Decisão de 08/12 neste projeto ("seguir o relatório da Fase 2") | J1 (avaliações negativas com o Agente da Jornada) como protótipo principal. Já implementado e validado com 4 execuções reais |

**Impacto na triagem:** com um só especialista, a triagem do Executivo vira escolha única, e a autonomia de delegar não aparece. Com os dois especialistas, o Executivo tem escolha de verdade nas naturezas compartilhadas (atraso, não recebimento, pedido incompleto).

**Opções:**
- **A (recomendada):** primeiro incremento da triagem com os dois especialistas e as duas entradas (avaliação negativa e pedido em risco).
- **B (fiel ao MASTER-005-R1):** primeiro incremento só com pedidos em risco e o Logístico. A Jornada entra no incremento seguinte, e a triagem nesse primeiro momento só demonstra prioridade e validação, sem escolha de destino.

Esta especificação não assume nenhuma das duas. A decisão é do grupo.

## 8. Incrementos

| # | Entrega | Custo OpenAI |
|---|---|---|
| 1 | Migração 003 aditiva (rodar com autorização); Executivo E0 (triagem) e E3 (avaliação); matriz de competências; validação de delegação; contratos Request, Execution e Response ligados aos eventos; entrada manual passando pelo Executivo; testes com modelo simulado (ScriptedModel) | zero nos testes |
| 2 | Reprodutor histórico com rodadas, pausar e limite; `data_corte` nas ferramentas; tela "Caixa de entrada (reprodução)"; diagrama novo | rodada de validação com 3 casos ≈ US$ 0,03–0,04, com ok antes |
| 3 | Padrões entre casos (segunda evolução) | a estimar |

**Custo estimado por caso**

| Etapa | Custo |
|---|---|
| E0 (triagem) | ≈ US$ 0,002 |
| Especialista | ≈ US$ 0,004–0,006 |
| E3 (avaliação) | ≈ US$ 0,002 |
| **Total por caso** | **≈ US$ 0,008–0,012** (+ ≈ US$ 0,005 se houver segunda delegação) |
| Rodada de 10 casos | ≈ US$ 0,10–0,15 |

## 9. Critérios de aceite

1. Nenhum caso novo chega ao especialista sem uma decisão `executivo.triagem` registrada antes.
2. Toda AgentRequest aponta para a AgentExecution do Executivo que a decidiu e para o resultado da validação.
3. Uma delegação incoerente com a matriz é recusada, registrada, corrigida uma vez ou escalada. Teste automatizado.
4. Toda AgentResponse liga as evidências aos eventos de ferramenta da linha do tempo.
5. O Executivo nunca aprova compensação nem penalidade; esses casos terminam em `aguardando_humano`.
6. Com a rodada pausada, nenhum caso novo começa; ao atingir o limite ou o orçamento, a rodada para e registra o motivo.
7. A interface mostra "data no histórico" e "processado em" em todos os casos de reprodução, e não usa "tempo real" nem "ao vivo".
8. Com `data_corte`, nenhuma ferramenta devolve registros posteriores à data simulada. Teste automatizado.
9. Os casos e eventos já existentes continuam legíveis depois da migração.
10. Falha técnica (rede, timeout) vira `falhou`, sem aprovação humana, como já acontece hoje.

## 10. Pendências de aprovação antes de implementar

- Decisão de escopo da seção 7 (A ou B).
- Rodar a migração 003 com a credencial de migração (aditiva; sem DROP nem recarga).
- Limites propostos: 2 delegações por caso, 5 casos por rodada (máximo 20), 1 correção.
- Rodadas reais pagas só depois do ok, com a estimativa acima.

## Status da implementação (incrementos 1 e 2, 08/12/2026)

- Decisão: **opção A**. Os dois especialistas entram no primeiro incremento.
- Migração `database/003_olist_ops_triagem_executiva.sql` aplicada com `scripts/setup_db.py --confirm --somente-ops`.
- **Matriz de competências:** fica em `olist_agents/competencias.py` (Python, não YAML).
  - A Jornada também cobre `produto_errado_ou_diferente`.
  - O Logístico ganhou o modo **L3**, investigação da entrega reclamada.
- **Agentes:**
  - Executivo E0 (triagem) e E3 (avaliação do retorno), com prompts em `agentes/executivo/e0_triagem.md` e `e3_avaliacao.md`.
  - Logístico L3, com prompt em `agentes/logistico/l3_entrega.md`.
- **Fluxo:** `Orquestrador.receber_avaliacao` / `receber_pedido` + `processar_caso`.
  - As rotas `POST /casos/avaliacao` e `/casos/pedido` passaram a usar esse fluxo.
  - Os métodos `abrir_*`/`executar_*` continuam para os testes legados.
- **Reprodução:** `olist_agents/reproducao.py` e as rotas `/reproducao/rodadas` (iniciar, pausar, retomar, parar).
  - Casos fechados pela regra não contam no limite da rodada.
- **Testes:** `tests/test_triagem.py` (modelo roteirizado, custo zero). A suíte completa tem 45 testes.
