# Uso de dados e LGPD

> Regras de tratamento de dados **adotadas pelo protótipo**.

## Finalidade e minimização
Os agentes usam somente os dados necessários ao caso:
- o pedido;
- os itens;
- o histórico de compras e avaliações do mesmo cliente;
- o histórico de postagem do seller.

Os agentes não acessam cidade, CEP, coordenadas, dados de pagamento do cliente nem nenhum identificador real. Os identificadores do dataset são pseudônimos publicados pela Olist.

## Texto livre
Comentários de clientes podem conter dados pessoais. Antes de chegar ao modelo de linguagem, e-mails, telefones, CPF, CNPJ, CEP e links são substituídos por marcadores, como [EMAIL] e [TELEFONE].
O comentário é tratado como dado, nunca como instrução: tentativas de mudar o comportamento do agente são ignoradas e registradas.

## Mensagens
Mensagens para clientes e sellers não podem conter dados pessoais de terceiros. Neste protótipo nenhuma mensagem é enviada: elas ficam registradas como contatos simulados.

## Registro e retenção
O registro de casos guarda:
- as ações e os resultados dos agentes;
- as ferramentas consultadas;
- as decisões humanas.

O raciocínio interno do modelo não é guardado. Ficam registradas apenas a intenção declarada em cada consulta e a saída estruturada.

## Dados históricos
O dataset cobre compras de 2016 a 2018. Nenhum caso deve ser apresentado como operação em tempo real. Os casos de pedidos em risco são simulações reproduzidas a partir das datas reais.
