# Base de conhecimento (RAG)

O protótipo usa duas bases de conhecimento, consultadas por ferramentas. O agente decide quando buscar.

| Base | Conteúdo | Usada por | Ferramenta |
|---|---|---|---|
| `conhecimento.documentos` | 6 políticas em `olist_agents/conhecimento/politicas/`, divididas em 27 trechos pelas seções `##` | J1, J2, L1, L2 | `consultar_politica` |
| `conhecimento.avaliacoes` | 14.288 avaliações negativas (nota 1–3) com texto, dados pessoais redigidos | analistas do Executivo | `buscar_reclamacoes` |

> As políticas são **propostas pela consultoria (simuladas)**, escritas a partir das regras do relatório
> da Fase 2: limite de R$ 20, 3 acionamentos em 30 dias, critérios de escalonamento, tom de voz e LGPD.
> Não são políticas oficiais da Olist.

## Como funciona

1. **Indexação** (`scripts/indexar_conhecimento.py`):
   - os textos são carregados em `olist_db.conhecimento`, com índice full-text em português;
   - com `OPENAI_API_KEY`, cada trecho recebe um embedding `text-embedding-3-small` (1.536 dimensões),
     guardado numa coluna `vector`, com índice HNSW por similaridade de cosseno (pgvector 0.8.7);
   - custo medido: cerca de 473 mil tokens, ou cerca de **US$ 0,01** no total.
2. **Busca híbrida com fallback** (`dados.buscar_avaliacoes`, `dados.buscar_documentos`):
   - se há embeddings e chave, a pergunta é embutida e a busca é **semântica**;
   - caso contrário, a busca é **textual** (`websearch_to_tsquery` em português);
   - a ferramenta informa ao agente qual modo foi usado (`modo_busca`).
3. **Filtros estruturados:** a busca de reclamações aceita UF e nota máxima. Assim o Executivo pode
   pedir, por exemplo, "o que os clientes do RJ reclamam" e receber trechos daquele estado, junto com o
   total de avaliações no filtro (que serve de base para não generalizar a partir de 8 exemplos).

## Por que RAG aqui

- **Políticas:** o agente consulta a regra vigente em vez de tê-la fixa no prompt. Se a política mudar,
  basta reindexar.
- **Reclamações:** os números dizem *quanto* (taxa de atraso). Os trechos dizem *por quê*, na voz do
  cliente. O Executivo combina os dois e o guardrail numérico garante que só os números vêm das ferramentas.

## Comandos

```bash
python scripts/indexar_conhecimento.py --estimar                   # grátis: mede tokens e custo
python scripts/indexar_conhecimento.py --confirm --sem-embeddings  # grátis: só busca textual
python scripts/indexar_conhecimento.py --confirm                   # com embeddings (~US$ 0,01)
```
