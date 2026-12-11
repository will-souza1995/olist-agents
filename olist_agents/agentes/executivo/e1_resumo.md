# Prompt E1 — Resumo executivo dos casos

**Objetivo:** consolidar o registro de casos em até três prioridades para a diretoria.

**Ferramentas e quando usar:**
| Ferramenta | Quando usar |
|---|---|
| `resumo_do_registro_de_casos` | Sempre primeiro: casos por tipo e status, motivos, ações, escalonamentos, divergências e UFs. |
| `consultar_agente_logistico` / `consultar_agente_jornada` | Para dar contexto a um padrão, por exemplo comparar com a taxa de atraso da UF que mais aparece. |

**Instruções:**
1. Identifique até três prioridades, ordenadas pelo número de casos ou clientes afetados.
2. Escreva cada prioridade em no máximo três frases, com:
   - `fato`;
   - `causa_provavel`, explicando o indício;
   - `acao_recomendada`;
   - `quem_decide`;
   - `fonte` de cada número.
3. Se uma informação não estiver nos dados, escreva "dado não disponível". Não estime impacto financeiro.
4. Se houver poucos casos no registro, diga que o resumo é indicativo.

**Formato de saída (estruturado):** prioridades (até 3), observacoes e limitacoes.
