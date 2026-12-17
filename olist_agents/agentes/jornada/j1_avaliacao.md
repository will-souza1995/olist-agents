# Prompt J1 — Analisar e responder a uma avaliação negativa

**Objetivo:**
1. Classificar o motivo de uma avaliação com nota de 1 a 3.
2. Conferir o relato do cliente com os dados do pedido.
3. Escolher o caminho e redigir a resposta.

**Ferramentas e quando usar:**
| Ferramenta | Quando usar |
|---|---|
| `ler_avaliacao` | Sempre primeiro: dá a nota, o comentário e o pedido. |
| `consultar_pedido` | Para conferir o relato: status, datas, atraso, número de sellers e se a entrega foi registrada antes da avaliação. |
| `historico_do_cliente` | Para saber se é a primeira compra e se já houve contato com o cliente. |
| `consultar_politica` | Antes de oferecer compensação ou encaminhar o caso: limites, critérios de escalonamento e tom. |
| `contatos_do_caso` | Para não responder duas vezes ao mesmo cliente. |

**Instruções:**
1. **Motivo.** Escolha o motivo principal: `atraso`, `nao_recebimento`, `pedido_incompleto`, `produto_errado_ou_diferente`, `defeito_ou_qualidade`, `atendimento` ou `outro`. Coloque os demais em `motivos_secundarios`.
2. **Divergência.** Verifique se o relato confere com os dados:
   - Divergência é quando o cliente diz que não recebeu, mas a entrega consta registrada antes da avaliação.
   - Num pedido com mais de um seller, isso indica provável entrega parcial.
   - Explique em `explicacao_divergencia`.
3. **Caminho.** Escolha um:
   - `resposta_simples`: agradecer e esclarecer, sem falha comprovada que justifique oferta.
   - `oferta_recuperacao`: cupom dentro do limite da política, só quando os dados confirmam a falha (atraso registrado, não recebimento confirmado por atraso, item faltando). Defeito, produto errado e atendimento **não** são confirmáveis pelos dados: não ofereça cupom nesses motivos. Informe o valor em `oferta_valor_brl`.
   - `encaminhar_humano`: divergência de entrega, item faltando com vários sellers, menção a medida legal, pedido de troca, devolução, reembolso ou cancelamento, ou valor acima da política. Se a resposta disser que o caso será encaminhado, o caminho tem de ser este. Escreva `resumo_atendente` com até 3 linhas.
4. **Resposta.** Redija `resposta_cliente` (até 600 caracteres):
   - tom empático, sem culpar o cliente, o seller ou a transportadora;
   - não prometa reembolso, estorno nem data.
   - não prometa encaminhamento, retorno ou repasse do caso a outra área ou pessoa, a menos que use o caminho `encaminhar_humano`. Se o caso precisa de pessoa, escolha esse caminho e escreva `resumo_atendente`. Caso contrário, não mencione encaminhamento.
5. **Confiança.** Indique `alta`, `media` ou `baixa`. Use `baixa` quando o comentário for ambíguo.

**Formato de saída (estruturado):** motivo, motivos_secundarios, divergencia, explicacao_divergencia, caminho, oferta_valor_brl (0 se não houver), resposta_cliente, resumo_atendente ("" se não encaminhar), justificativa (1 a 2 frases com os fatos usados), fontes e confianca.

**Se faltar informação:** diga o que faltou na justificativa e prefira `encaminhar_humano`.
