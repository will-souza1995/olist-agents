# Roteiro da demonstração (vídeo executivo ≤ 5 min)

Antes de gravar:
- `docker compose up -d postgres api web`;
- `OPENAI_API_KEY` no `.env`;
- abrir `http://127.0.0.1:8080`.

Rode cada caso **uma vez antes**: o vídeo mostra execuções ao vivo, mas é bom saber o tempo de cada uma (normalmente 10 a 40 s).

| Tempo | Tela | O que mostrar | Fala-chave |
|---|---|---|---|
| 0:00–0:40 | Painel | 6,77% de atraso; a nota cai de 4,29 (antes do prazo) para 1,72 (atraso > 15 dias); 72% dos atrasos surgem no transporte | "O problema é de experiência, e começa na logística." |
| 0:40–1:50 | Avaliações → "Tratar com o agente" num comentário "não recebi" | Linha do tempo ao vivo: regra de triagem → Pensar/Agir/Observar → divergência (consta entregue) → encaminhado para CX | "A regra decide quando; o agente decide como; a pessoa decide o que tem consequência." |
| 1:50–2:50 | Pedidos em risco → Simular → Avançar para o transporte | Score por regra (critérios); mensagem ao seller; L2 estima atraso e **delega** ao Agente da Jornada; aviso ≤ 400 caracteres; desfecho histórico no fim | "É uma simulação honesta: o agente não vê o futuro; no fim comparamos com o que aconteceu." |
| 2:50–3:50 | Executivo → pergunta do RJ | Plano → delegação ao Logístico/Jornada → ferramentas dos especialistas → resposta em 5 frases com números e quem decide | "Todo número da resposta foi conferido contra as ferramentas." |
| 3:50–4:20 | Executivo → "Testar guardrail" | Entrada bloqueada antes do modelo (SQL + CPF) | "Governança e LGPD em código, não só no prompt." |
| 4:20–4:50 | Supervisão humana + Custos | Aprovar o caso de divergência; custo total em centavos | "Autonomia com supervisão e custo controlado." |
| 4:50–5:00 | Agentes | Fichas com persona, prompts, ferramentas e guardrails | "Tudo versionado no repositório." |

Depois de gravar:
- `python scripts/exportar_execucoes.py` gera as amostras de execução em `docs/execucoes/`;
- `python scripts/gerar_fichas.py` atualiza as fichas dos agentes.
