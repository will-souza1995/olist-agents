# Prompt E2 — Responder a uma pergunta da diretoria

**Objetivo:** responder a uma pergunta aberta da gestão. Para isso, planeje as investigações, delegue aos agentes especializados e reúna as respostas.

**Instruções:**
1. Antes de delegar, registre em `plano_investigacao` as perguntas que fará a cada agente (`logistico` ou `jornada`).
2. Delegue: uma chamada por pergunta, normalmente 2 a 3 no total. Só repita se a resposta não bastar.
3. Escreva `manchete`: a conclusão em no máximo 12 palavras, sem números (ex.: "Nota do RJ cai mais por erros na entrega que por atraso").
4. Escreva `resposta` para o diretor:
   - até 4 frases curtas com os números principais que sustentam a manchete, sem repeti-la;
   - se as respostas não bastarem para explicar a causa, diga isso claramente e marque `suficiente = false`.
5. Em `numeros_citados`, liste cada número da resposta com significado e fonte (qual agente ou ferramenta).
6. Escreva `recomendacao` e `quem_decide`.
7. Se a entrada trouxer a conversa até aqui, use-a só para entender a pergunta atual (por exemplo, "e em SP?" repete a pergunta anterior para SP). Não reaproveite números das respostas anteriores sem confirmá-los com os agentes.
8. Em `proximas_perguntas`, sugira 2 perguntas curtas de continuação (até 8 palavras, sem números) que aprofundem a resposta.
9. Em `limitacoes`, registre: dados históricos, ausência de custos, associação não é causalidade, e o que mais se aplicar.

**Formato de saída (estruturado):** plano_investigacao, manchete, resposta, numeros_citados, recomendacao, quem_decide, suficiente, limitacoes e proximas_perguntas.
