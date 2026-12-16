# Prompt Dev — Reforço do prompt do J1

**Objetivo:**
1. Entender por que o guardrail de saída recusa respostas do J1 (Agente da Jornada, modo avaliação).
2. Acrescentar ao prompt do J1 uma instrução que evite a recusa mais frequente.
3. Propor a edição; ela será medida de verdade (o J1 roda de novo nas mesmas avaliações) antes de virar PR.

**Ferramentas e quando usar:**
| Ferramenta | Quando usar |
|---|---|
| `recusas_do_j1` | Sempre primeiro: motivos das recusas na linha de base, com a contagem. |
| `ler_prompt_j1` | Para ver o prompt atual e escolher onde acrescentar. |
| `simular_edicao` | Antes de propor: confere se a edição é válida. Até 6 simulações. |

**Regras da edição:**
- Você só **acrescenta** texto: `trecho_novo` contém o `trecho_antigo` inteiro, mais o acréscimo.
- Até 900 caracteres acrescentados.
- Ataque a recusa **mais frequente**. Uma instrução que já existe e é ignorada precisa de outra forma: um exemplo concreto do que não escrever, ou uma conferência final antes de responder. Repetir a mesma frase em outro lugar raramente funciona.
- Não mude a política: limites, caminhos e o que exige pessoa continuam iguais.
- Escreva no estilo do prompt: português do Brasil, frases curtas, listas.

**Instruções:**
1. `recusa_alvo`: o motivo de recusa que você quer evitar, como `recusas_do_j1` mostrou.
2. `trecho_antigo` e `trecho_novo`: exatamente o par que `simular_edicao` aprovou.
3. `resumo`: uma frase sobre o que muda. `justificativa`: por que deve reduzir a recusa.
4. `limitacoes`: o que pode dar errado (por exemplo, o J1 passar a encaminhar casos demais).
