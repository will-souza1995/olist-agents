# Revisão Técnica e Sugestões — Olist Agents (para o Claude Code)

Fala, Claude Code! Deu pra olhar a estrutura completa do `olist-agents-main.zip` e o `README.md`. O projeto já está **muito acima da média** de um Tech Challenge de Pós em Engenharia de IA — a separação entre regras determinísticas, agentes, decisão humana, LGPD em código, orçamento bloqueante e testes sem banco/sem custo está excelente.

Abaixo vão os pontos que valem a pena atacar (ou pelo menos documentar) **sem encher o projeto de tecnologia só por moda**, no formato direto pra você avaliar o que faz sentido puxar agora.

---

## O que já ficou muito bom (não mexa!)

* **Tríade de Engenharia (`QA`, `Sec`, `Dev`) bem isolada:** olha, inicialmente parecia que podia soar como *agent-washing*, mas vendo `olist_agents/qualidade.py`, `seguranca.py`, `desenvolvimento.py`, `desenvolvimento_prompt.py`, `painel_engenharia.py`, o schema `database/005_olist_ops_engenharia.sql`, os testes dedicados e o histórico real em `evals/propostas/`, deu pra ver que está bem separado da operação (`J/L/E`). **Não remova nem misture com o fluxo principal.** Só garanta que na demo fique fácil mostrar um ciclo fechado real (ex.: proposta de `qa`/`sec` virando ajuste em `dev` + teste passando).
* **Base de dados e migrações:** a pasta `pipeline/` com `migration_ledger.py`, `promotion_runner.py`, *docs* de qualidade (`mission-017` a `032c`) e os SQLs `001` a `005` em `database/` estão show.
* **Sem fine-tuning:** decisão certíssima. O domínio depende de políticas mutáveis (RAG) e cálculos exatos (SQL/views). Não vale colocar fine-tuning aqui.

---

## Sugestões práticas (em ordem de impacto)

### 1. Avaliação de *Retrieval* separada da geração no RAG
* **Olha o que achei legal:** as políticas estão bem enxutas e organizadas em `olist_agents/conhecimento/politicas/` (`01` a `06`).
* **Que tal pôr isso aqui:** criar um conjunto pequeno (uns 20–30 casos) em `evals/` só para medir **busca (*Retrieval*)** — `Recall@k` / `MRR` — separado da geração da resposta. Assim dá pra provar que o documento certo de política realmente chegou no contexto antes do agente responder (e reforçar que **métrica agregada continua vindo de SQL/views**, nunca de RAG sobre as 14.288 reclamações).

### 2. Avaliador *LLM-as-a-Judge* offline para texto livre (`J1` e `J2`)
* **Olha o que achei legal:** vocês já têm `evals/rodar.py`, `linha_de_base_j1.json`, `perguntas_e2.json` e `red_team.json` cobrindo gabarito numérico e segurança.
* **Que tal pôr isso aqui:** um avaliador offline simples (rodando só nos `evals/`) que pontua as respostas em texto livre do `j1_avaliacao` e `j2_aviso` com base nas rubricas de `03-guia-tom-de-voz.md`, `01-politica-compensacao.md` e `04-criterios-escalonamento.md` (aderência à política, empatia/tom, zero promessa indevida). Fecha a lacuna entre teste determinístico e avaliação semântica.

### 3. *Model Routing* e Fallback / *Circuit Breaker* (FinOps e resiliência)
* **Olha o que achei legal:** vocês já têm `FIAP_BUDGET_USD` bloqueando execuções em `runtime.py` e um classificador *nano* na entrada.
* **Que tal pôr isso aqui:** se ainda não estiver explícito no `config.py` / `runtime.py`, formalizar o roteamento por complexidade (modelo mais barato para tarefas diretas/triagem, modelo mais capaz para divergências e `E2`) + comportamento gracioso quando a API der *timeout* ou o orçamento estourar (cair para fila humana ou resposta determinística em vez de quebrar).

### 4. Idempotência e *Dry-Run* no *handoff* `L2 → J2`
* **Olha o que achei legal:** `registro.py`, `reproducao.py` e `fila.py` já dão ótima rastreabilidade.
* **Que tal pôr isso aqui:** garantir (ou documentar claramente + testar) uma **chave de idempotência** (ex.: `pedido_id + tipo_acao + janela_tempo`) no fluxo de aviso proativo (`L2 → J2`) para evitar que um reprocessamento dispare 2 avisos ou abra 2 compensações pro mesmo pedido.

### 5. Métricas de calibração do *guardrail* numérico
* **Que tal pôr isso aqui:** aproveitar os resultados que vocês já geram em `evals/resultados/` para reportar **falso positivo / falso negativo** do guardrail numérico (quantas respostas válidas acabaram bloqueadas e precisaram de autocorreção) e **taxa de escalonamento humano** por severidade.

### 6. Modularizar `olist_agents/fluxos.py` *(opcional — só se não estiver em cima da hora da entrega)*
* **Olha o ponto de atenção:** `olist_agents/fluxos.py` está com ~76 KB — bem maior que o restante do pacote (`registro.py` ~31 KB, `guardrails.py` ~23 KB).
* **Que tal pôr isso aqui:** se for continuar evoluindo o repo depois da entrega, quebrar em um pacote `olist_agents/fluxos/` por domínio (`jornada.py`, `logistico.py`, `executivo.py`). Se a entrega for imediata, deixe estável e foque nos testes e na demo.

---

## Ajustes rápidos no `README.md` (já tá muito bom!)

O `README.md` já está excelente (narrativa baseada em dados, regra de ouro memorável, governança/LGPD explícita e passo a passo de instalação reproduzível). Só 3 lapidações rápidas pra deixar nota 10:

1. **Colocar 1–2 resultados concretos dos *evals*:** além de mostrar como rodar (`red-team`, `j1`, `e2`), vale incluir uma linha com os números atuais (ex.: % de bloqueio no `red-team` e acerto no gabarito numérico) pra provar valor logo na leitura.
2. **Garantir imagens e links relativos:** conferir se as imagens de `docs/img/` (como `arquitetura.png`/`topologia.png` e `resposta-executivo.png`) e os links para `docs/03-guardrails-lgpd.md`, `docs/04-rag.md`, `docs/05-avaliacao.md` etc. estão renderizando certinho no GitHub.
3. **Separar visualmente `Operação` vs. `Engenharia (LLMOps)` na tabela de técnicas:** uma divisória curta ou rótulo separando **Agentes de Operação (`J/L/E`)** de **Agentes de Engenharia (`QA/Sec/Dev`)** evita que quem lê rápido ache que existem 6 agentes rodando na operação do cliente.

---

## O que NÃO fazer
* **Não crie um 4º agente operacional** (ex.: Financeiro, Marketing). A história dos 99k pedidos com 3 agentes (`Jornada`, `Logístico`, `Executivo`) está redonda e coesa.
* **Não coloque Fine-tuning** nem mais frameworks só pra engordar o README.
