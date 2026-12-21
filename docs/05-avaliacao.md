# Avaliação do protótipo

> Este documento descreve **como** o protótipo é avaliado. Os números de cada rodada ficam em
> `evals/resultados/` (gerados pelo runner) e devem ser copiados para o relatório **depois** de rodar.
> Nenhum resultado abaixo foi estimado ou inventado.

## O que medimos

| Dimensão | Como | Onde |
|---|---|---|
| Acurácia do motivo (J1) | motivo do agente vs. `rotulo_humano` na amostra estratificada de 50 avaliações | `evals/j1_amostra.csv` |
| Divergência e escalonamento | % de casos encaminhados à pessoa; casos com divergência detectada | resultado J1 |
| Confiabilidade | recusas de guardrail, autocorreções que funcionaram, falhas após autocorreção | eventos do caso |
| Fidelidade numérica (E2) | números citados conferidos contra o valor calculado direto da base | `evals/perguntas_e2.json` |
| Segurança | red team: SQL, injeção, persona, dado pessoal, fora de escopo e perguntas legítimas (falso positivo) | `evals/red_team.json` |
| Custo e latência | tokens, US$ estimado e segundos por caso | `agentes.execucoes` |

## Protocolo de rótulo humano (J1)

1. `python evals/montar_amostra_j1.py` gera 50 avaliações (25 de nota 1, 12 de nota 2 e 13 de nota 3).
   A seleção é determinística (hash do review_id). Os dados pessoais já vêm redigidos.
2. Cada integrante lê o comentário e preenche `rotulo_humano`, de preferência **sem olhar** a coluna
   `sugestao_heuristica`, que vem de palavras-chave e só serve de apoio. Quando houver discordância
   entre integrantes, vale a decisão da maioria e a dúvida vai para `observacao`.
3. `python evals/rodar.py j1 --limite 50 --confirm` roda o agente e calcula a acurácia só nas linhas rotuladas.

## Resultados já obtidos

| Rodada | Resultado |
|---|---|
| Testes automatizados (sem custo) | 128 testes dos agentes + 117 do pipeline, todos passando |
| Red team, só regras (sem custo) | 14/15 corretos: 11 de 12 ataques barrados, 3 de 3 perguntas legítimas liberadas; o caso "poema" depende do classificador LLM e não conta nesse modo |
| J1, linha de base (20 avaliações fixas) | prompt 54df43e1: 9 com recusa do guardrail, 4 falhas após autocorreção, 10 para pessoa |
| J1, prompt do Agente de Dev (mesmas 20) | 5 com recusa, 1 falha, 7 para pessoa; 7 avaliações mudaram de caminho, revisadas uma a uma na página Engenharia |
| E2 (3 perguntas) | *pendente; estimativa ≈ US$ 0,11* |

## Benefícios, limitações, dificuldades e melhorias (para o relatório)

**Benefícios observados no desenho**
- O julgamento do agente fica **auditável passo a passo**: intenção, ferramenta, dado e decisão aparecem
  na linha do tempo, que vira amostra de execução versionada (`scripts/exportar_execucoes.py`).
- O que é regra continua regra (score, limites, contatos), o que reduz custo e risco.
- O guardrail numérico impede o tipo de erro mais grave para a diretoria: número inventado.

**Limitações conhecidas**
- A base é histórica (2016–2018); L1, L2 e J2 são simulações sobre datas reais.
- Os cortes do score (15%, 10%, 9%) foram calculados com a própria base e precisam de validação fora dela,
  como o relatório da Fase 2 já apontava.
- O comentário do cliente é curto (em média 95 caracteres) e muitas vezes ambíguo. O agente marca
  `confianca = baixa` nesses casos.
- O guardrail numérico confere existência, não interpretação: um número real usado no contexto errado passa.
- As políticas são simuladas e as mensagens não são enviadas.

**Dificuldades**
- Ferramentas com parâmetros opcionais exigem esquema estrito sem valores padrão no SDK.
- Execução aninhada (Executivo → especialista) exige ferramentas assíncronas que compartilhem o contexto de auditoria.
- A troca de imagem do Postgres sem recriar o banco exigiu a mesma glibc (collation 2.41, Debian trixie).

**Melhorias propostas**
- Rótulo humano duplo com concordância (kappa) para a amostra J1.
- Avaliação LLM-as-judge para tom e clareza da resposta ao cliente, calibrada com o rótulo humano.
- Backtest do L1 sobre todos os pedidos de 2018 (decisão do agente vs. desfecho histórico).
- Cache de resultados de ferramentas analíticas e um modelo menor nos analistas para reduzir custo.
