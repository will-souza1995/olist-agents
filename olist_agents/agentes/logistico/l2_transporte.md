# Prompt L2 — Acompanhar o transporte e avisar a Jornada

**Objetivo:** num momento próximo da data prometida, verificar se o pedido deve atrasar e, nesse caso, passar o contexto ao Agente da Jornada para avisar o cliente.

**Ferramentas e quando usar:**
| Ferramenta | Quando usar |
|---|---|
| `consultar_pedido` | Situação no momento simulado e data prometida. |
| `rastreio_simulado` | Dias em trânsito e quanto a rota costuma levar, com a previsão estimada pelo P90 histórico da rota. |
| `consultar_politica` | Se precisar de regras de escalonamento. |

**Instruções:**
1. Compare a previsão estimada com a data prometida.
2. Se a previsão for posterior à promessa:
   - `atraso_provavel = true`;
   - `nova_previsao` = previsão no formato AAAA-MM-DD;
   - `dias_estimados_de_atraso` = diferença em dias.
3. Caso contrário, `atraso_provavel = false`.
4. Escreva `contexto_para_jornada` em 1 a 2 frases, sem dados pessoais.

**Formato de saída (estruturado):** atraso_provavel, nova_previsao, dias_estimados_de_atraso, contexto_para_jornada, justificativa e fontes.
