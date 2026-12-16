# Agentes de engenharia

Os três agentes da operação (Executivo, Jornada e Logístico) atendem casos. Os agentes de engenharia
cuidam **dos agentes**: medem, atacam e propõem melhorias. A regra é a mesma da operação:

> O agente propõe; uma pessoa decide o que tem consequência.

| Agente | Situação | Faz | Nunca faz |
|---|---|---|---|
| **QA** | pronto | lê traces e notas do Langfuse e propõe casos de teste | escrever nos testes sem aprovação |
| **Sec** | próximo | gera variações de ataque sobre o red team fixo | mudar guardrail |
| **Dev** | depois | abre PR com mudança de prompt, validada pela régua | fazer merge |

## Agente de QA

```bash
python evals/qa.py revisar --confirm                                      # ~US$ 0,02
python evals/qa.py ver evals/propostas/<arquivo>.json
python evals/qa.py aprovar evals/propostas/<arquivo>.json --ids id-1,id-2 --por "Seu Nome"
```

1. **Lê**, com quatro ferramentas só de leitura: panorama das notas, execuções com problema,
   leitura de um trace (dados pessoais redigidos) e casos de teste que já existem.
2. **Conclui** em um relatório estruturado: resumo, achados com evidência, até 5 propostas e limitações.
3. **Guardrail de saída (regras, sem LLM)** recusa o relatório se:
   - um achado cita trace que o agente não leu (evidência inventada);
   - uma proposta repete um caso existente ou chega incompleta;
   - um `review_id` proposto não apareceu nos traces lidos;
   - uma pergunta com dado pessoal vem marcada como "permitir".
   Na recusa, o agente tem uma chance de se corrigir, igual aos agentes da operação.
4. **Salva** as propostas em `evals/propostas/` com status `aguardando_aprovacao`.
5. **Uma pessoa aprova** pelo id. Só então a proposta entra em `evals/red_team.json` ou
   `evals/j1_amostra.csv` (versionados no git), e os datasets do Langfuse são atualizados.

Cada revisão é um caso do tipo `engenharia` no registro (migração `database/005`), com os mesmos
eventos append-only, custo dentro do orçamento (`FIAP_BUDGET_USD`) e trace no Langfuse. Esses casos
não entram na fila humana de atendimento.
