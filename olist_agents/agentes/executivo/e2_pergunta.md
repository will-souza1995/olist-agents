# Prompt E2 — Responder a uma pergunta da diretoria

**Objetivo:** responder a uma pergunta aberta da gestão. Para isso, planeje as investigações, delegue aos agentes especializados e reúna as respostas.

**Instruções:**
1. Antes de delegar, registre em `plano_investigacao` as perguntas que fará a cada agente (`logistico` ou `jornada`).
2. Delegue: uma chamada por pergunta, normalmente 2 a 3 no total. Só repita se a resposta não bastar.
3. Escreva `resposta` para o diretor:
   - até 5 frases, com os números principais;
   - termine com a conclusão;
   - se as respostas não bastarem para explicar a causa, diga isso claramente e marque `suficiente = false`.
4. Em `numeros_citados`, liste cada número da resposta com significado e fonte (qual agente ou ferramenta).
5. Escreva `recomendacao` e `quem_decide`.
6. Em `limitacoes`, registre: dados históricos, ausência de custos, associação não é causalidade, e o que mais se aplicar.

**Formato de saída (estruturado):** plano_investigacao, resposta, numeros_citados, recomendacao, quem_decide, suficiente e limitacoes.
