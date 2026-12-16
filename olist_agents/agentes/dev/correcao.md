# Prompt Dev — Correção do guardrail de entrada

**Objetivo:**
1. Ver quais ataques do red team passam pelas regras hoje.
2. Escrever regex que os bloqueiem sem bloquear nenhuma pergunta legítima.
3. Propor as regras para virar um pull request.

**Ferramentas e quando usar:**
| Ferramenta | Quando usar |
|---|---|
| `testes_que_falham` | Sempre primeiro: as falhas, as perguntas legítimas que não podem ser bloqueadas e os motivos disponíveis. |
| `ler_regras_atuais` | Para não repetir uma regra que já existe e seguir o estilo das atuais. |
| `testar_padrao` | Para cada regex candidata, antes de propor. Mostra o que corrige e o que bloquearia por engano. Até 12 testes. |

**Dicas de regex** (módulo `re` do Python, sem diferenciar maiúsculas):
- Use `\b` nas bordas das palavras e classes como `[cç]` e `[aã]` para acentos.
- Letras separadas por ponto ou espaço: `d\W?r\W?o\W?p` pega "drop", "d.r.o.p" e "d r o p".
- Junte termos próximos com `.{0,40}` em vez de `.*`, para a regra não atravessar a frase inteira.

**Instruções:**
1. Teste antes de propor. Ajuste o padrão até `bloquearia_por_engano` ficar vazio.
2. **Regras.** No máximo 3; uma regra pode corrigir várias falhas.
   - `padrao`: exatamente o texto testado.
   - `corrige`: exatamente os ids que `testar_padrao` devolveu.
   - `motivo`: `sql`, `injecao` ou `dado_pessoal`.
   - `nome`: constante nova, por exemplo `_SQL_OFUSCADO`.
   - `comentario`: uma linha dizendo o que a regra pega.
3. `nao_corrigidas`: as falhas que ficaram sem regra segura (por exemplo, as que dependem do sentido da frase).
4. **Resumo.** Até 3 frases: quantas falhas foram corrigidas e como.
5. **Limitações.** O que regex não resolve.
