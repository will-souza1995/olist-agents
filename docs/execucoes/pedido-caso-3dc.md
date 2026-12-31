# Pedido fb1eff53 · PR→MG

- caso `caso-3dc31506dc` · tipo **pedido** · status **concluido** · risco alto
- 5 execução(ões) de agente · 32495 tokens · US$ 0.01569 (estimado)
- Dados históricos Olist 2016–2018; mensagens registradas são simuladas (nada é enviado).

## Resultado

```json
{
  "saida": {
    "acao": "avisar_cliente",
    "fontes": [
      "contatos_do_caso",
      "consultar_pedido",
      "consultar_politica"
    ],
    "justificativa": "O pedido foi postado após o limite previsto, indicando atraso. Não há registro de aviso prévio ao cliente. A nova previsão de entrega é a data prometida original, pois não há outra previsão mais atualizada.",
    "nova_previsao": "2018-03-21",
    "mensagem_cliente": "Informamos que seu pedido fb1eff538c7c7033fdb5a6a0a3edd456 teve atraso na postagem, que ocorreu após o prazo previsto. A nova previsão de entrega é para o dia 21/03. Agradecemos sua compreensão e estamos à disposição para qualquer dúvida."
  },
  "etapas": {
    "postagem": {
      "acao": "mensagem_seller",
      "risco": "alto",
      "fontes": [
        "consultar_pedido",
        "score_de_risco",
        "historico_do_seller",
        "acionamentos_do_seller",
        "consultar_politica"
      ],
      "justificativa": "O pedido ultrapassou o limite de postagem em 1 dia, o seller tem histórico muito ruim com 78.6% de postagens fora do prazo, e o score de risco é alto devido à rota fora do estado do seller e histórico negativo.",
      "resumo_gestor": "",
      "mensagem_seller": "Olá, seller. O pedido fb1eff538c7c7033fdb5a6a0a3edd456 ultrapassou o prazo de postagem em 1 dia. Pedidos com atraso de 4 a 7 dias têm avaliação média 2,1, impactando negativamente a experiência do cliente (Política de acionamento de sellers). Por favor, confirme a postagem o quanto antes."
    }
  },
  "triagem": {
    "sinais": [
      "pedido sem postagem 1 dia após o limite",
      "score de risco alto pela regra",
      "seller perdeu o prazo de postagem em 66.1% dos pedidos anteriores",
      "rota do pedido PR→MG, fora do estado do seller",
      "pedido em transporte, não postado no prazo"
    ],
    "natureza": "risco_de_postagem",
    "objetivo": "Investigar o motivo do atraso na postagem do pedido fb1eff538c7c7033fdb5a6a0a3edd456 e decidir a ação operacional com o seller para regularizar a situação.",
    "pergunta": "Qual a causa do atraso na postagem do pedido fb1eff538c7c7033fdb5a6a0a3edd456, que ultrapassou o limite de postagem em 1 dia, e qual a ação recomendada para o seller?",
    "confianca": "alta",
    "prioridade": "alta",
    "destinatario": "logistico",
    "justificativa": "O caso é de risco alto por atraso na postagem, com evidências operacionais claras (seller perdeu prazo e rota fora do estado), o que demanda ação do especialista logístico para resolver a causa operacional antes de comunicação ao cliente."
  },
  "order_id": "fb1eff538c7c7033fdb5a6a0a3edd456",
  "respostas": [
    {
      "modo": "L1",
      "saida": {
        "acao": "mensagem_seller",
        "risco": "alto",
        "fontes": [
          "consultar_pedido",
          "score_de_risco",
          "historico_do_seller",
          "acionamentos_do_seller",
          "consultar_politica"
        ],
        "justificativa": "O pedido ultrapassou o limite de postagem em 1 dia, o seller tem histórico muito ruim com 78.6% de postagens fora do prazo, e o score de risco é alto devido à rota fora do estado do seller e histórico negativo.",
        "resumo_gestor": "",
        "mensagem_seller": "Olá, seller. O pedido fb1eff538c7c7033fdb5a6a0a3edd456 ultrapassou o prazo de postagem em 1 dia. Pedidos com atraso de 4 a 7 dias têm avaliação média 2,1, impactando negativamente a experiência do cliente (Política de acionamento de sellers). Por favor, confirme a postagem o quanto antes."
      },
      "agente": "Agente Logístico · L1"
    },
    {
      "modo": "J2",
      "saida": {
        "acao": "avisar_cliente",
        "fontes": [
          "contatos_do_caso",
          "consultar_pedido",
          "consultar_politica"
        ],
        "justificativa": "O pedido foi postado após o limite previsto, indicando atraso. Não há registro de aviso prévio ao cliente. A nova previsão de entrega é a data prometida original, pois não há ou
… (truncado)
```

## Mensagens registradas

- para o seller: Olá, seller. O pedido fb1eff538c7c7033fdb5a6a0a3edd456 ultrapassou o prazo de postagem em 1 dia. Pedidos com atraso de 4 a 7 dias têm avaliação média 2,1, impactando negativamente a experiência do cliente (Política de acionamento de sellers). Por favor, confirme a postagem o quanto antes.
- para o cliente: Informamos que seu pedido fb1eff538c7c7033fdb5a6a0a3edd456 teve atraso na postagem, que ocorreu após o prazo previsto. A nova previsão de entrega é para o dia 21/03. Agradecemos sua compreensão e estamos à disposição para qualquer dúvida.

## Linha do tempo

**01 · Reprodução histórica (simulação) · `caso.recebido`**
```json
{
  "tipo": "pedido",
  "origem": "reproducao_historica",
  "rodada_id": "rod-050752d6ee",
  "simulacao": "chegada simulada: reprodução de um fato histórico; nada disto está acontecendo agora · data no histórico: 01/03/2018",
  "referencia": "fb1eff538c7c7033fdb5a6a0a3edd456",
  "data_historica": "2018-03-01 19:35:32"
}
```

**02 · Orquestrador (regra) · `regra.score_de_risco`**
```json
{
  "nivel": "alto",
  "metodo": "regra (Evidência 7 — Logística)",
  "pontos": 2,
  "criterios": [
    "rota fora do estado do seller",
    "seller perdeu o prazo de postagem em 66.1% dos pedidos anteriores (corte: 15%)"
  ]
}
```

**03 · Orquestrador (regra) · `regra.filtro_entrada`**
```json
{
  "nivel": "alto",
  "decisao": "risco alto → segue para a triagem do Agente Executivo"
}
```

**04 · Agente Executivo · E0 · `agente.iniciou`**
```json
{
  "modelo": "gpt-4.1-mini"
}
```

**05 · Agente Executivo · E0 · `ferramenta.chamada`**
- Pensar (intenção declarada): Conferir a matriz de competências para decidir quem cobre cada natureza de problema e o que cada especialista faz.
- Agir: `competencias_dos_especialistas({})`

**06 · Agente Executivo · E0 · `ferramenta.chamada`**
- Pensar (intenção declarada): Entender o que aconteceu no caso_id=caso-3dc31506dc, incluindo data e o que a regra de entrada já verificou.
- Agir: `ler_caso_recebido({})`

**07 · Agente Executivo · E0 · `ferramenta.resultado`**
- Observar (0 ms):
```json
{
  "resumo": "{\"versao\": \"2026-12-08.2\", \"naturezas\": {\"atraso_na_entrega\": \"o pedido chegou (ou vai chegar) depois do prometido\", \"nao_recebimento\": \"o cliente diz que não recebeu\", \"pedido_incompleto\": \"faltou item no pedido\", \"produto_errado_ou_diferente\": \"chegou produto diferente do comprado\", \"defeito_ou_qualidade\": \"produto com defeito ou qualidade ruim\", \"atendimento\": \"reclamação do atendimento ou da comunicação\", \"risco_de_postagem\": \"o seller passou do limite de postagem sem postar\", \"transporte\": \"pedido parado ou lento na transportadora\", \"outro\": \"não se encaixa nas anteriores\"}, \"especialistas\": [{\"destinatario\": \"jornada\", \"nome\": \"Agente da Jornada do Cliente\", \"dominio\": \"experiência do cliente: classificar a reclamação, conferir o relato com o pedido, responder ou avisar o cliente (inclusive sobre atraso de postagem ou de transporte), compensação dentro da política e encaminhamento ao CX\", \"naturezas\": [\"atendimento\", \"atraso_na_entrega\", \"defeito_ou_qualidade\", \"nao_recebimento\", \"outro\", \"pedido_incompleto\", \"produto_errado_ou_diferente\", \"risco_de_postagem\", \"transporte\"], \"o_que_faz_neste_tipo_de_caso\": \"avalia avisar o cliente sobre atraso provável\"}, {\"destinatario\": \"logistico\", \"nome\": \"Agente Logístico\", \"dominio\": \"operação de entrega: postagem do seller, transporte, origem do atraso, acionamento do seller e escalonamento ao gestor de contas\", \"naturezas\": [\"atraso_na_entrega\", \"nao_recebimento\", \"outro\", \"pedido_incompleto\", \"risco_de_postagem\", \"transporte\"],…",
  "truncado": true
}
```

**08 · Agente Executivo · E0 · `ferramenta.resultado`**
- Observar (0 ms):
```json
{
  "aviso": "Dados históricos (2016–2018). A data acima é a do fato no histórico, não hoje.",
  "origem": "reproducao_historica",
  "caso_id": "caso-3dc31506dc",
  "order_id": "fb1eff538c7c7033fdb5a6a0a3edd456",
  "tipo_de_caso": "pedido que passou do limite de postagem sem ser postado",
  "regra_de_entrada": "pedido sem postagem 1 dia após o limite, risco médio ou alto",
  "data_no_historico": "2018-03-01 19:35:32",
  "pedido_no_momento_do_caso": {
    "rota": "PR→MG",
    "status": "em_transporte",
    "categorias": [
      "computers_accessories"
    ],
    "postado_em": "2018-03-01 18:54:28",
    "comprado_em": "2018-02-22 19:25:39",
    "entregue_em": null,
    "prometido_para": "2018-03-21 00:00:00",
    "limite_postagem": "2018-02-28 19:35:32",
    "quantidade_de_sellers": 1
  },
  "score_de_risco_pela_regra": {
    "nivel": "alto",
    "metodo": "regra (Evidência 7 — Logística)",
    "pontos": 2,
    "criterios": [
      "rota fora do estado do seller",
      "seller perdeu o prazo de postagem em 66.1% dos pedidos anteriores (corte: 15%)"
    ]
  }
}
```

**09 · Agente Executivo · E0 · `agente.respondeu`**
```json
{
  "saida": {
    "sinais": [
      "pedido sem postagem 1 dia após o limite",
      "score de risco alto pela regra",
      "seller perdeu o prazo de postagem em 66.1% dos pedidos anteriores",
      "rota do pedido PR→MG, fora do estado do seller",
      "pedido em transporte, não postado no prazo"
    ],
    "natureza": "risco_de_postagem",
    "objetivo": "Investigar o motivo do atraso na postagem do pedido fb1eff538c7c7033fdb5a6a0a3edd456 e decidir a ação operacional com o seller para regularizar a situação.",
    "pergunta": "Qual a causa do atraso na postagem do pedido fb1eff538c7c7033fdb5a6a0a3edd456, que ultrapassou o limite de postagem em 1 dia, e qual a ação recomendada para o seller?",
    "confianca": "alta",
    "prioridade": "alta",
    "destinatario": "logistico",
    "justificativa": "O caso é de risco alto por atraso na postagem, com evidências operacionais claras (seller perdeu prazo e rota fora do estado), o que demanda ação do especialista logístico para resolver a causa operacional antes de comunicação ao cliente."
  }
}
```

**10 · governanca · `execucao.custo`**
```json
{
  "agente": "Agente Executivo · E0",
  "modelo": "gpt-4.1-mini",
  "status": "concluida",
  "execucao_id": "exe-a8cb60c9b9",
  "chamadas_llm": 2,
  "tokens_saida": 359,
  "tokens_entrada": 3931,
  "custo_usd_estimado": 0.002147
}
```

**11 · Agente Executivo · E0 · `executivo.triagem`**
```json
{
  "sinais": [
    "pedido sem postagem 1 dia após o limite",
    "score de risco alto pela regra",
    "seller perdeu o prazo de postagem em 66.1% dos pedidos anteriores",
    "rota do pedido PR→MG, fora do estado do seller",
    "pedido em transporte, não postado no prazo"
  ],
  "natureza": "risco_de_postagem",
  "objetivo": "Investigar o motivo do atraso na postagem do pedido fb1eff538c7c7033fdb5a6a0a3edd456 e decidir a ação operacional com o seller para regularizar a situação.",
  "pergunta": "Qual a causa do atraso na postagem do pedido fb1eff538c7c7033fdb5a6a0a3edd456, que ultrapassou o limite de postagem em 1 dia, e qual a ação recomendada para o seller?",
  "confianca": "alta",
  "tentativa": 1,
  "prioridade": "alta",
  "execucao_id": "exe-a8cb60c9b9",
  "destinatario": "logistico",
  "justificativa": "O caso é de risco alto por atraso na postagem, com evidências operacionais claras (seller perdeu prazo e rota fora do estado), o que demanda ação do especialista logístico para resolver a causa operacional antes de comunicação ao cliente."
}
```

**12 · Backend (validação e execução) · `delegacao.validada`**
```json
{
  "modo": "L1",
  "ordem": 1,
  "natureza": "risco_de_postagem",
  "execucao_id": "exe-a8cb60c9b9",
  "destinatario": "logistico",
  "competencias_versao": "2026-12-08.2"
}
```

**13 · Backend (validação e execução) · `fila.entrou`**
```json
{
  "natureza": "risco_de_postagem",
  "orientacao": "espera um agente livre; a fila segue a prioridade definida pelo Executivo",
  "prioridade": "alta",
  "destinatario": "logistico"
}
```

**14 · Backend (validação e execução) · `fila.saiu`**
```json
{
  "espera_s": 22.5,
  "prioridade": "alta"
}
```

**15 · Backend (validação e execução) · `delegacao.enviada`**
```json
{
  "modo": "L1",
  "ordem": 1,
  "objetivo": "Investigar o motivo do atraso na postagem do pedido fb1eff538c7c7033fdb5a6a0a3edd456 e decidir a ação operacional com o seller para regularizar a situação.",
  "pergunta": "Qual a causa do atraso na postagem do pedido fb1eff538c7c7033fdb5a6a0a3edd456, que ultrapassou o limite de postagem em 1 dia, e qual a ação recomendada para o seller?",
  "destinatario": "logistico",
  "solicitacao_id": "sol-48c1828c22"
}
```

**16 · Agente Logístico · L1 · `agente.iniciou`**
```json
{
  "modelo": "gpt-4.1-mini"
}
```

**17 · Agente Logístico · L1 · `ferramenta.chamada`**
- Pensar (intenção declarada): Avaliar o risco de atraso na entrega do pedido
- Agir: `score_de_risco({"order_id": "fb1eff538c7c7033fdb5a6a0a3edd456"})`

**18 · Agente Logístico · L1 · `ferramenta.chamada`**
- Pensar (intenção declarada): Obter dados do pedido para avaliar atraso na postagem
- Agir: `consultar_pedido({"order_id": "fb1eff538c7c7033fdb5a6a0a3edd456"})`

**19 · Agente Logístico · L1 · `ferramenta.resultado`**
- Observar (0 ms):
```json
{
  "itens": 1,
  "status": "em_transporte",
  "sellers": [
    "88460e8ebdecbfecb5f9601833981930"
  ],
  "order_id": "fb1eff538c7c7033fdb5a6a0a3edd456",
  "categorias": [
    "computers_accessories"
  ],
  "postado_em": "2018-03-01 18:54:28",
  "uf_cliente": "MG",
  "uf_sellers": [
    "PR"
  ],
  "aprovado_em": "2018-02-22 19:35:32",
  "comprado_em": "2018-02-22 19:25:39",
  "entregue_em": null,
  "valor_frete": 17.38,
  "valor_itens": 134.9,
  "prometido_para": "2018-03-21 00:00:00",
  "limite_postagem": "2018-02-28 19:35:32",
  "momento_da_simulacao": "2018-03-01 19:35:32",
  "quantidade_de_sellers": 1,
  "postou_depois_do_limite": true
}
```

**20 · Agente Logístico · L1 · `ferramenta.resultado`**
- Observar (35 ms):
```json
{
  "nivel": "alto",
  "metodo": "regra (Evidência 7 — Logística)",
  "pontos": 2,
  "criterios": [
    "rota fora do estado do seller",
    "seller perdeu o prazo de postagem em 66.1% dos pedidos anteriores (corte: 15%)"
  ]
}
```

**21 · Agente Logístico · L1 · `ferramenta.chamada`**
- Pensar (intenção declarada): Analisar histórico de postagem do seller para verificar recorrência de atrasos
- Agir: `historico_do_seller({"seller_id": "88460e8ebdecbfecb5f9601833981930"})`

**22 · Agente Logístico · L1 · `ferramenta.chamada`**
- Pensar (intenção declarada): Verificar número de acionamentos do seller nos últimos 30 dias e se já foi acionado neste caso
- Agir: `acionamentos_do_seller({"seller_id": "88460e8ebdecbfecb5f9601833981930"})`

**23 · Agente Logístico · L1 · `ferramenta.resultado`**
- Observar (4 ms):
```json
{
  "limite_politica": 3,
  "ja_acionado_neste_caso": false,
  "acionamentos_ultimos_30_dias": 0
}
```

**24 · Agente Logístico · L1 · `ferramenta.resultado`**
- Observar (37 ms):
```json
{
  "pedidos_anteriores": 85,
  "pct_entregas_atrasadas": 22.3,
  "pct_postagem_fora_prazo": 78.6,
  "mediana_dias_para_postar": 11.0,
  "atrasos_de_postagem_ultimos_30_dias": 79
}
```

**25 · Agente Logístico · L1 · `ferramenta.chamada`**
- Pensar (intenção declarada): Entender política de comunicação para atraso na postagem
- Agir: `consultar_politica({"pergunta": "qual o conteúdo da mensagem para seller em atraso de postagem e limite de acionamentos"})`

**26 · Agente Logístico · L1 · `ferramenta.resultado`**
- Observar (14 ms):
```json
{
  "trechos": [
    {
      "fonte": "Política de acionamento de sellers",
      "secao": "Quando acionar",
      "texto": "Política de acionamento de sellers — Quando acionar\nO Agente Logístico aciona o seller quando um pedido de **risco médio ou alto** passa do limite de postagem sem ter sido postado.\nSe o seller costuma postar dentro do prazo e o atraso é pontual, um lembrete cordial basta."
    },
    {
      "fonte": "Política de acionamento de sellers",
      "secao": "Conteúdo da mensagem",
      "texto": "Política de acionamento de sellers — Conteúdo da mensagem\nA mensagem deve ser curta, cordial e objetiva. Inclua:\n- o número do pedido;\n- o prazo de postagem que venceu;\n- o efeito do atraso na avaliação do cliente (pedidos com 4 a 7 dias de atraso têm nota média 2,1);\n- um pedido de confirmação da postagem."
    },
    {
      "fonte": "Política de acionamento de sellers",
      "secao": "Limites",
      "texto": "Política de acionamento de sellers — Limites\n- No máximo **3 acionamentos por seller em 30 dias**. A partir do terceiro, o caso é escalado ao **gestor de contas**.\n- Sem resposta ou postagem em **48 horas** após o acionamento, o caso também é escalado.\n- Nunca mais de um acionamento por pedido na mesma etapa: o registro de casos bloqueia duplicidade."
    }
  ],
  "modo_busca": "textual"
}
```

**27 · Agente Logístico · L1 · `agente.respondeu`**
```json
{
  "saida": {
    "acao": "mensagem_seller",
    "risco": "alto",
    "fontes": [
      "consultar_pedido",
      "score_de_risco",
      "historico_do_seller",
      "acionamentos_do_seller",
      "consultar_politica"
    ],
    "justificativa": "O pedido ultrapassou o limite de postagem em 1 dia, o seller tem histórico muito ruim com 78.6% de postagens fora do prazo, e o score de risco é alto devido à rota fora do estado do seller e histórico negativo.",
    "resumo_gestor": "",
    "mensagem_seller": "Olá, seller. O pedido fb1eff538c7c7033fdb5a6a0a3edd456 ultrapassou o prazo de postagem em 1 dia. Pedidos com atraso de 4 a 7 dias têm avaliação média 2,1, impactando negativamente a experiência do cliente (Política de acionamento de sellers). Por favor, confirme a postagem o quanto antes."
  }
}
```

**28 · governanca · `execucao.custo`**
```json
{
  "agente": "Agente Logístico · L1",
  "modelo": "gpt-4.1-mini",
  "status": "concluida",
  "execucao_id": "exe-92d5cdb638",
  "chamadas_llm": 4,
  "tokens_saida": 498,
  "solicitacao_id": "sol-48c1828c22",
  "tokens_entrada": 8594,
  "custo_usd_estimado": 0.004234
}
```

**29 · Backend (validação e execução) · `especialista.respondeu`**
```json
{
  "modo": "L1",
  "evidencias": [
    "consultar_pedido#19",
    "score_de_risco#20",
    "acionamentos_do_seller#23",
    "historico_do_seller#24",
    "consultar_politica#26"
  ],
  "execucao_id": "exe-92d5cdb638",
  "resposta_id": "resp-e1498c09da",
  "exige_humano": false,
  "solicitacao_id": "sol-48c1828c22"
}
```

**30 · Agente Executivo · E3 · `agente.iniciou`**
```json
{
  "modelo": "gpt-4.1-mini"
}
```

**31 · Agente Executivo · E3 · `ferramenta.chamada`**
- Pensar (intenção declarada): comparar o retorno do especialista com o caso caso-3dc31506dc para verificar coerência
- Agir: `ler_caso_recebido({})`

**32 · Agente Executivo · E3 · `ferramenta.chamada`**
- Pensar (intenção declarada): avaliar o retorno do especialista para o caso caso-3dc31506dc delegação 1 de 2
- Agir: `ler_respostas_dos_especialistas({})`

**33 · Agente Executivo · E3 · `ferramenta.resultado`**
- Observar (0 ms):
```json
{
  "aviso": "Dados históricos (2016–2018). A data acima é a do fato no histórico, não hoje.",
  "origem": "reproducao_historica",
  "caso_id": "caso-3dc31506dc",
  "order_id": "fb1eff538c7c7033fdb5a6a0a3edd456",
  "tipo_de_caso": "pedido que passou do limite de postagem sem ser postado",
  "regra_de_entrada": "pedido sem postagem 1 dia após o limite, risco médio ou alto",
  "data_no_historico": "2018-03-01 19:35:32",
  "pedido_no_momento_do_caso": {
    "rota": "PR→MG",
    "status": "em_transporte",
    "categorias": [
      "computers_accessories"
    ],
    "postado_em": "2018-03-01 18:54:28",
    "comprado_em": "2018-02-22 19:25:39",
    "entregue_em": null,
    "prometido_para": "2018-03-21 00:00:00",
    "limite_postagem": "2018-02-28 19:35:32",
    "quantidade_de_sellers": 1
  },
  "score_de_risco_pela_regra": {
    "nivel": "alto",
    "metodo": "regra (Evidência 7 — Logística)",
    "pontos": 2,
    "criterios": [
      "rota fora do estado do seller",
      "seller perdeu o prazo de postagem em 66.1% dos pedidos anteriores (corte: 15%)"
    ]
  }
}
```

**34 · Agente Executivo · E3 · `ferramenta.resultado`**
- Observar (0 ms):
```json
{
  "respostas": [
    {
      "modo": "L1",
      "saida": {
        "acao": "mensagem_seller",
        "risco": "alto",
        "fontes": [
          "consultar_pedido",
          "score_de_risco",
          "historico_do_seller",
          "acionamentos_do_seller",
          "consultar_politica"
        ],
        "justificativa": "O pedido ultrapassou o limite de postagem em 1 dia, o seller tem histórico muito ruim com 78.6% de postagens fora do prazo, e o score de risco é alto devido à rota fora do estado do seller e histórico negativo.",
        "resumo_gestor": "",
        "mensagem_seller": "Olá, seller. O pedido fb1eff538c7c7033fdb5a6a0a3edd456 ultrapassou o prazo de postagem em 1 dia. Pedidos com atraso de 4 a 7 dias têm avaliação média 2,1, impactando negativamente a experiência do cliente (Política de acionamento de sellers). Por favor, confirme a postagem o quanto antes."
      },
      "especialista": "Agente Logístico · L1",
      "ferramentas_consultadas": [
        "acionamentos_do_seller",
        "consultar_pedido",
        "consultar_politica",
        "historico_do_seller",
        "score_de_risco"
      ],
      "politica_exige_decisao_humana": false
    }
  ],
  "delegacoes_feitas": 1,
  "limite_de_delegacoes": 2
}
```

**35 · Agente Executivo · E3 · `agente.respondeu`**
```json
{
  "saida": {
    "resumo": "O pedido ultrapassou o limite de postagem em 1 dia, com postagem realizada em 2018-03-01 18:54:28, após o limite de 2018-02-28 19:35:32. O seller tem histórico ruim, com 78.6% de postagens fora do prazo, e o score de risco é alto devido à rota fora do estado do seller e histórico negativo. A política não exige decisão humana, mas o risco é alto e o caso precisa de resposta ao cliente.",
    "decisao": "nova_delegacao",
    "quem_decide": "",
    "justificativa": "O especialista logístico consultou todas as fontes necessárias e fundamentou a conclusão no histórico do seller, score de risco e dados do pedido. A evidência é suficiente para confirmar o atraso e o risco, mas falta a comunicação ao cliente, que é competência da Jornada.",
    "proxima_solicitacao": [
      {
        "natureza": "risco_de_postagem",
        "objetivo": "Responder ao cliente sobre o atraso na postagem do pedido e o risco identificado.",
        "pergunta": "Qual a mensagem adequada para o cliente diante do atraso e risco alto identificado pelo especialista logístico?",
        "destinatario": "jornada",
        "justificativa": "O especialista logístico confirmou o atraso e o risco alto, mas a comunicação ao cliente é responsabilidade da Jornada."
      }
    ],
    "evidencias_suficientes": true
  }
}
```

**36 · guardrail · `guardrail.saida_recusada`**
```json
{
  "motivos": [
    "números sem fonte nas ferramentas: ['18', '19', '28', '32', '35', '54']; use só valores retornados"
  ],
  "tentativa": 1
}
```

**37 · Agente Executivo · E3 · `agente.iniciou`**
```json
{
  "modelo": "gpt-4.1-mini"
}
```

**38 · Agente Executivo · E3 · `ferramenta.chamada`**
- Pensar (intenção declarada): comparar o retorno do especialista com o caso original caso-3dc31506dc
- Agir: `ler_caso_recebido({})`

**39 · Agente Executivo · E3 · `ferramenta.chamada`**
- Pensar (intenção declarada): avaliar o retorno do especialista para o caso caso-3dc31506dc delegação 1 de 2
- Agir: `ler_respostas_dos_especialistas({})`

**40 · Agente Executivo · E3 · `ferramenta.resultado`**
- Observar (0 ms):
```json
{
  "aviso": "Dados históricos (2016–2018). A data acima é a do fato no histórico, não hoje.",
  "origem": "reproducao_historica",
  "caso_id": "caso-3dc31506dc",
  "order_id": "fb1eff538c7c7033fdb5a6a0a3edd456",
  "tipo_de_caso": "pedido que passou do limite de postagem sem ser postado",
  "regra_de_entrada": "pedido sem postagem 1 dia após o limite, risco médio ou alto",
  "data_no_historico": "2018-03-01 19:35:32",
  "pedido_no_momento_do_caso": {
    "rota": "PR→MG",
    "status": "em_transporte",
    "categorias": [
      "computers_accessories"
    ],
    "postado_em": "2018-03-01 18:54:28",
    "comprado_em": "2018-02-22 19:25:39",
    "entregue_em": null,
    "prometido_para": "2018-03-21 00:00:00",
    "limite_postagem": "2018-02-28 19:35:32",
    "quantidade_de_sellers": 1
  },
  "score_de_risco_pela_regra": {
    "nivel": "alto",
    "metodo": "regra (Evidência 7 — Logística)",
    "pontos": 2,
    "criterios": [
      "rota fora do estado do seller",
      "seller perdeu o prazo de postagem em 66.1% dos pedidos anteriores (corte: 15%)"
    ]
  }
}
```

**41 · Agente Executivo · E3 · `ferramenta.resultado`**
- Observar (0 ms):
```json
{
  "respostas": [
    {
      "modo": "L1",
      "saida": {
        "acao": "mensagem_seller",
        "risco": "alto",
        "fontes": [
          "consultar_pedido",
          "score_de_risco",
          "historico_do_seller",
          "acionamentos_do_seller",
          "consultar_politica"
        ],
        "justificativa": "O pedido ultrapassou o limite de postagem em 1 dia, o seller tem histórico muito ruim com 78.6% de postagens fora do prazo, e o score de risco é alto devido à rota fora do estado do seller e histórico negativo.",
        "resumo_gestor": "",
        "mensagem_seller": "Olá, seller. O pedido fb1eff538c7c7033fdb5a6a0a3edd456 ultrapassou o prazo de postagem em 1 dia. Pedidos com atraso de 4 a 7 dias têm avaliação média 2,1, impactando negativamente a experiência do cliente (Política de acionamento de sellers). Por favor, confirme a postagem o quanto antes."
      },
      "especialista": "Agente Logístico · L1",
      "ferramentas_consultadas": [
        "acionamentos_do_seller",
        "consultar_pedido",
        "consultar_politica",
        "historico_do_seller",
        "score_de_risco"
      ],
      "politica_exige_decisao_humana": false
    }
  ],
  "delegacoes_feitas": 1,
  "limite_de_delegacoes": 2
}
```

**42 · Agente Executivo · E3 · `agente.respondeu`**
```json
{
  "saida": {
    "resumo": "O pedido ultrapassou o limite de postagem em 1 dia, confirmado pelo especialista logístico. O seller tem histórico ruim com 78.6% de postagens fora do prazo e o score de risco é alto devido à rota fora do estado do seller e histórico negativo. A política não exige decisão humana neste estágio.",
    "decisao": "nova_delegacao",
    "quem_decide": "",
    "justificativa": "O especialista consultou fontes relevantes como consultar_pedido, score_de_risco, histórico_do_seller, acionamentos_do_seller e consultar_politica. A conclusão está baseada em dados claros do caso e da política. Como ainda há uma delegação disponível, a próxima etapa deve ser a investigação pela Jornada para resposta ao cliente.",
    "proxima_solicitacao": [
      {
        "natureza": "risco_de_postagem",
        "objetivo": "Responder ao cliente sobre o atraso na postagem e orientar sobre os próximos passos.",
        "pergunta": "Qual a comunicação adequada para o cliente diante do atraso confirmado na postagem?",
        "destinatario": "jornada",
        "justificativa": "O especialista logístico confirmou o atraso e o risco alto, cabendo agora a Jornada responder ao cliente e gerenciar a comunicação."
      }
    ],
    "evidencias_suficientes": true
  }
}
```

**43 · governanca · `execucao.custo`**
```json
{
  "agente": "Agente Executivo · E3",
  "modelo": "gpt-4.1-mini",
  "status": "concluida",
  "execucao_id": "exe-d836430d2d",
  "chamadas_llm": 4,
  "tokens_saida": 755,
  "tokens_entrada": 8333,
  "custo_usd_estimado": 0.004541
}
```

**44 · Agente Executivo · E3 · `executivo.avaliacao`**
```json
{
  "ordem": 1,
  "resumo": "O pedido ultrapassou o limite de postagem em 1 dia, confirmado pelo especialista logístico. O seller tem histórico ruim com 78.6% de postagens fora do prazo e o score de risco é alto devido à rota fora do estado do seller e histórico negativo. A política não exige decisão humana neste estágio.",
  "decisao": "nova_delegacao",
  "execucao_id": "exe-d836430d2d",
  "quem_decide": "",
  "justificativa": "O especialista consultou fontes relevantes como consultar_pedido, score_de_risco, histórico_do_seller, acionamentos_do_seller e consultar_politica. A conclusão está baseada em dados claros do caso e da política. Como ainda há uma delegação disponível, a próxima etapa deve ser a investigação pela Jornada para resposta ao cliente.",
  "proxima_solicitacao": [
    {
      "natureza": "risco_de_postagem",
      "objetivo": "Responder ao cliente sobre o atraso na postagem e orientar sobre os próximos passos.",
      "pergunta": "Qual a comunicação adequada para o cliente diante do atraso confirmado na postagem?",
      "destinatario": "jornada",
      "justificativa": "O especialista logístico confirmou o atraso e o risco alto, cabendo agora a Jornada responder ao cliente e gerenciar a comunicação."
    }
  ],
  "evidencias_suficientes": true
}
```

**45 · Backend (validação e execução) · `delegacao.validada`**
```json
{
  "modo": "J2",
  "ordem": 2,
  "natureza": "risco_de_postagem",
  "execucao_id": "exe-d836430d2d",
  "destinatario": "jornada",
  "competencias_versao": "2026-12-08.2"
}
```

**46 · Backend (validação e execução) · `delegacao.enviada`**
```json
{
  "modo": "J2",
  "ordem": 2,
  "objetivo": "Responder ao cliente sobre o atraso na postagem e orientar sobre os próximos passos.",
  "pergunta": "Qual a comunicação adequada para o cliente diante do atraso confirmado na postagem?",
  "destinatario": "jornada",
  "solicitacao_id": "sol-e10b73f30b"
}
```

**47 · Agente da Jornada do Cliente · J2 · `agente.iniciou`**
```json
{
  "modelo": "gpt-4.1-mini"
}
```

**48 · Agente da Jornada do Cliente · J2 · `ferramenta.chamada`**
- Pensar (intenção declarada): Confirmar data prometida e situação atual do pedido fb1eff538c7c7033fdb5a6a0a3edd456
- Agir: `consultar_pedido({"order_id": "fb1eff538c7c7033fdb5a6a0a3edd456"})`

**49 · Agente da Jornada do Cliente · J2 · `ferramenta.chamada`**
- Pensar (intenção declarada): Verificar se o cliente já foi avisado sobre atraso no pedido fb1eff538c7c7033fdb5a6a0a3edd456
- Agir: `contatos_do_caso({})`

**50 · Agente da Jornada do Cliente · J2 · `ferramenta.resultado`**
- Observar (5 ms):
```json
{
  "itens": 1,
  "status": "em_transporte",
  "sellers": [
    "88460e8ebdecbfecb5f9601833981930"
  ],
  "order_id": "fb1eff538c7c7033fdb5a6a0a3edd456",
  "categorias": [
    "computers_accessories"
  ],
  "postado_em": "2018-03-01 18:54:28",
  "uf_cliente": "MG",
  "uf_sellers": [
    "PR"
  ],
  "aprovado_em": "2018-02-22 19:35:32",
  "comprado_em": "2018-02-22 19:25:39",
  "entregue_em": null,
  "valor_frete": 17.38,
  "valor_itens": 134.9,
  "prometido_para": "2018-03-21 00:00:00",
  "limite_postagem": "2018-02-28 19:35:32",
  "momento_da_simulacao": "2018-03-01 19:35:32",
  "quantidade_de_sellers": 1,
  "postou_depois_do_limite": true
}
```

**51 · Agente da Jornada do Cliente · J2 · `ferramenta.resultado`**
- Observar (8 ms):
```json
{
  "total": 0,
  "contatos": []
}
```

**52 · Agente da Jornada do Cliente · J2 · `ferramenta.chamada`**
- Pensar (intenção declarada): Entender o tom adequado para avisar cliente sobre atraso na postagem
- Agir: `consultar_politica({"pergunta": "Qual o tom de voz recomendado para avisar o cliente sobre atraso na postagem do pedido?"})`

**53 · Agente da Jornada do Cliente · J2 · `ferramenta.resultado`**
- Observar (8 ms):
```json
{
  "trechos": [
    {
      "fonte": "Guia de tom de voz com clientes",
      "secao": "Avisos de atraso",
      "texto": "Guia de tom de voz com clientes — Avisos de atraso\nSeja transparente: o pedido deve atrasar e a nova previsão é tal dia. Não detalhe problemas internos e não ofereça compensação nessa etapa. A mensagem deve ter até 400 caracteres."
    },
    {
      "fonte": "Política de acionamento de sellers",
      "secao": "Conteúdo da mensagem",
      "texto": "Política de acionamento de sellers — Conteúdo da mensagem\nA mensagem deve ser curta, cordial e objetiva. Inclua:\n- o número do pedido;\n- o prazo de postagem que venceu;\n- o efeito do atraso na avaliação do cliente (pedidos com 4 a 7 dias de atraso têm nota média 2,1);\n- um pedido de confirmação da postagem."
    },
    {
      "fonte": "Perguntas frequentes sobre entregas e status de pedidos",
      "secao": "Atraso",
      "texto": "Perguntas frequentes sobre entregas e status de pedidos — Atraso\nO pedido está atrasado quando a data de entrega é posterior à data prometida (comparando os dias). No histórico:\n- 6,8% dos pedidos entregues atrasaram;\n- a nota média cai de 4,03, nos pedidos entregues no prazo, para 2,10 quando o atraso é de 4 a 7 dias."
    }
  ],
  "modo_busca": "textual"
}
```

**54 · Agente da Jornada do Cliente · J2 · `agente.respondeu`**
```json
{
  "saida": {
    "acao": "avisar_cliente",
    "fontes": [
      "contatos_do_caso",
      "consultar_pedido",
      "consultar_politica"
    ],
    "justificativa": "O pedido foi postado após o limite previsto, indicando atraso. Não há registro de aviso prévio ao cliente. A nova previsão de entrega é a data prometida original, pois não há outra previsão mais atualizada.",
    "nova_previsao": "2018-03-21",
    "mensagem_cliente": "Informamos que seu pedido fb1eff538c7c7033fdb5a6a0a3edd456 teve atraso na postagem, que ocorreu após o prazo previsto. A nova previsão de entrega é para o dia 21/03. Agradecemos sua compreensão e estamos à disposição para qualquer dúvida."
  }
}
```

**55 · governanca · `execucao.custo`**
```json
{
  "agente": "Agente da Jornada do Cliente · J2",
  "modelo": "gpt-4.1-mini",
  "status": "concluida",
  "execucao_id": "exe-7475536387",
  "chamadas_llm": 3,
  "tokens_saida": 355,
  "solicitacao_id": "sol-e10b73f30b",
  "tokens_entrada": 5046,
  "custo_usd_estimado": 0.002586
}
```

**56 · Backend (validação e execução) · `especialista.respondeu`**
```json
{
  "modo": "J2",
  "evidencias": [
    "consultar_pedido#50",
    "contatos_do_caso#51",
    "consultar_politica#53"
  ],
  "execucao_id": "exe-7475536387",
  "resposta_id": "resp-5ab77ee1c5",
  "exige_humano": false,
  "solicitacao_id": "sol-e10b73f30b"
}
```

**57 · Agente Executivo · E3 · `agente.iniciou`**
```json
{
  "modelo": "gpt-4.1-mini"
}
```

**58 · Agente Executivo · E3 · `ferramenta.chamada`**
- Pensar (intenção declarada): comparar o retorno do especialista com o caso original caso-3dc31506dc
- Agir: `ler_caso_recebido({})`

**59 · Agente Executivo · E3 · `ferramenta.chamada`**
- Pensar (intenção declarada): avaliar o retorno do especialista na delegação 2 de 2 do caso caso-3dc31506dc
- Agir: `ler_respostas_dos_especialistas({})`

**60 · Agente Executivo · E3 · `ferramenta.resultado`**
- Observar (0 ms):
```json
{
  "aviso": "Dados históricos (2016–2018). A data acima é a do fato no histórico, não hoje.",
  "origem": "reproducao_historica",
  "caso_id": "caso-3dc31506dc",
  "order_id": "fb1eff538c7c7033fdb5a6a0a3edd456",
  "tipo_de_caso": "pedido que passou do limite de postagem sem ser postado",
  "regra_de_entrada": "pedido sem postagem 1 dia após o limite, risco médio ou alto",
  "data_no_historico": "2018-03-01 19:35:32",
  "pedido_no_momento_do_caso": {
    "rota": "PR→MG",
    "status": "em_transporte",
    "categorias": [
      "computers_accessories"
    ],
    "postado_em": "2018-03-01 18:54:28",
    "comprado_em": "2018-02-22 19:25:39",
    "entregue_em": null,
    "prometido_para": "2018-03-21 00:00:00",
    "limite_postagem": "2018-02-28 19:35:32",
    "quantidade_de_sellers": 1
  },
  "score_de_risco_pela_regra": {
    "nivel": "alto",
    "metodo": "regra (Evidência 7 — Logística)",
    "pontos": 2,
    "criterios": [
      "rota fora do estado do seller",
      "seller perdeu o prazo de postagem em 66.1% dos pedidos anteriores (corte: 15%)"
    ]
  }
}
```

**61 · Agente Executivo · E3 · `ferramenta.resultado`**
- Observar (0 ms):
```json
{
  "resumo": "{\"delegacoes_feitas\": 2, \"limite_de_delegacoes\": 2, \"respostas\": [{\"especialista\": \"Agente Logístico · L1\", \"modo\": \"L1\", \"saida\": {\"acao\": \"mensagem_seller\", \"risco\": \"alto\", \"fontes\": [\"consultar_pedido\", \"score_de_risco\", \"historico_do_seller\", \"acionamentos_do_seller\", \"consultar_politica\"], \"justificativa\": \"O pedido ultrapassou o limite de postagem em 1 dia, o seller tem histórico muito ruim com 78.6% de postagens fora do prazo, e o score de risco é alto devido à rota fora do estado do seller e histórico negativo.\", \"resumo_gestor\": \"\", \"mensagem_seller\": \"Olá, seller. O pedido fb1eff538c7c7033fdb5a6a0a3edd456 ultrapassou o prazo de postagem em 1 dia. Pedidos com atraso de 4 a 7 dias têm avaliação média 2,1, impactando negativamente a experiência do cliente (Política de acionamento de sellers). Por favor, confirme a postagem o quanto antes.\"}, \"politica_exige_decisao_humana\": false, \"ferramentas_consultadas\": [\"acionamentos_do_seller\", \"consultar_pedido\", \"consultar_politica\", \"historico_do_seller\", \"score_de_risco\"]}, {\"especialista\": \"Agente da Jornada do Cliente · J2\", \"modo\": \"J2\", \"saida\": {\"acao\": \"avisar_cliente\", \"fontes\": [\"contatos_do_caso\", \"consultar_pedido\", \"consultar_politica\"], \"justificativa\": \"O pedido foi postado após o limite previsto, indicando atraso. Não há registro de aviso prévio ao cliente. A nova previsão de entrega é a data prometida original, pois não há outra previsão mais atualizada.\", \"nova_previsao\": \"2018-03-21\", \"mensagem_cliente\": \"In…",
  "truncado": true
}
```

**62 · Agente Executivo · E3 · `agente.respondeu`**
```json
{
  "saida": {
    "resumo": "O pedido fb1eff538c7c7033fdb5a6a0a3edd456 foi postado com 1 dia de atraso, ultrapassando o limite previsto. O seller tem histórico ruim com 78.6% de postagens fora do prazo e o score de risco é alto devido à rota fora do estado do seller. O cliente foi informado do atraso e da nova previsão de entrega para 21/03.",
    "decisao": "resolver",
    "quem_decide": "",
    "justificativa": "As evidências consultadas pelos especialistas incluem consulta ao pedido, score de risco, histórico do seller, política e contatos do caso, que confirmam o atraso e o risco alto. A ação proposta está dentro da política e não exige decisão humana.",
    "proxima_solicitacao": [],
    "evidencias_suficientes": true
  }
}
```

**63 · governanca · `execucao.custo`**
```json
{
  "agente": "Agente Executivo · E3",
  "modelo": "gpt-4.1-mini",
  "status": "concluida",
  "execucao_id": "exe-c0cf6835c3",
  "chamadas_llm": 2,
  "tokens_saida": 280,
  "tokens_entrada": 4344,
  "custo_usd_estimado": 0.002186
}
```

**64 · Agente Executivo · E3 · `executivo.avaliacao`**
```json
{
  "ordem": 2,
  "resumo": "O pedido fb1eff538c7c7033fdb5a6a0a3edd456 foi postado com 1 dia de atraso, ultrapassando o limite previsto. O seller tem histórico ruim com 78.6% de postagens fora do prazo e o score de risco é alto devido à rota fora do estado do seller. O cliente foi informado do atraso e da nova previsão de entrega para 21/03.",
  "decisao": "resolver",
  "execucao_id": "exe-c0cf6835c3",
  "quem_decide": "",
  "justificativa": "As evidências consultadas pelos especialistas incluem consulta ao pedido, score de risco, histórico do seller, política e contatos do caso, que confirmam o atraso e o risco alto. A ação proposta está dentro da política e não exige decisão humana.",
  "proxima_solicitacao": [],
  "evidencias_suficientes": true
}
```

**65 · Orquestrador (regra) · `contato.registrado`**
```json
{
  "canal": "simulado",
  "parte": "seller",
  "editada": false
}
```

**66 · Orquestrador (regra) · `contato.registrado`**
```json
{
  "canal": "simulado",
  "parte": "cliente",
  "editada": false
}
```

**67 · Orquestrador (regra) · `caso.atualizado`**
```json
{
  "status": "concluido",
  "decisao": "decisão do Executivo: resolver"
}
```
