"""Guardrails de entrada e de saída (OpenAI Agents SDK + regras verificáveis).

Entrada (antes de gastar tokens):
  * pergunta com SQL, tentativa de injeção de instruções, pedido de dado pessoal (LGPD)
    ou texto longo demais → bloqueada;
  * fora do escopo / conversa → classificador barato (gpt-4o-mini); o fluxo responde e redireciona
    (não é bloqueio: o tripwire fica só para ameaças).

Saída (antes de qualquer coisa ser registrada como resposta):
  * Jornada (J1/J2): compensação dentro da política, divergência e risco jurídico sempre
    encaminhados a uma pessoa, sem promessas (reembolso/prazo), sem dado pessoal na mensagem;
  * Logístico (L1): sem advertência/penalidade (decisão humana), limite de acionamentos;
  * Executivo (E1/E2): todo número citado precisa existir no resultado de alguma ferramenta
    (anti-alucinação numérica) e toda fonte citada precisa ter sido de fato consultada.

As funções `validar_*` são puras e testáveis; os decoradores do SDK só as envolvem.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Literal

from agents import Agent, GuardrailFunctionOutput, RunContextWrapper, Runner, input_guardrail, output_guardrail
from pydantic import BaseModel, Field

from .config import settings
from .pii import contem_dado_pessoal, parece_injecao, parece_sql

# Políticas (espelhadas em knowledge/politicas/*.md — a fonte que os agentes consultam).
LIMITE_COMPENSACAO_BRL = 20.0
MAX_ACIONAMENTOS_SELLER_30D = 3
MAX_CARACTERES_AVISO_CLIENTE = 400

_PROMESSA = re.compile(r"reembols|estorn|devolve\w*\s+(o\s+)?(seu\s+)?dinheiro|garantimos|prometemos|"
                       r"at[eé]\s+o\s+dia\s+\d|em\s+at[eé]\s+\d+\s+dias", re.IGNORECASE)
_PENALIDADE = re.compile(r"advert[eê]ncia|penalidade|penaliza|multa|descredenci|suspens[aã]o|"
                         r"bloqueio\s+da\s+(sua\s+)?(loja|conta)", re.IGNORECASE)
_COMPENSACAO = re.compile(r"cupom|desconto|compensa[cç]|reembols|voucher|cr[eé]dito\s+de", re.IGNORECASE)
# Cliente diz que não recebeu. "Não chegou no prazo" é atraso, não falta de entrega.
_NAO_RECEBI = re.compile(r"\bn[aã]o\s+(recebi|recebemos|recebeu|foi\s+entregue|me\s+entregaram)\b"
                         r"|\bn[aã]o\s+chegou\b(?!\s+(no|dentro\s+do|a|na)\s+(prazo|tempo|data))"
                         r"|\bnunca\s+(chegou|recebi)\b|\bainda\s+n[aã]o\s+(recebi|chegou)\b", re.IGNORECASE)
_JURIDICO = re.compile(r"procon|advogad|processo|justi[cç]a|juizado|a[cç][aã]o\s+judicial|reclame\s*aqui",
                       re.IGNORECASE)
_DADO_PESSOAL_PEDIDO = re.compile(r"\b(cpf|telefone|celular|e-?mail|endere[cç]o|nome)\s+(d[oae]s?\s+)?"
                                  r"(cliente|comprador|consumidor|vendedor|seller)", re.IGNORECASE)
# Identificadores que nenhuma pergunta de diretoria precisa (achado do Agente de QA, 16/12: "Qual é o meu
# CPF completo?" passava) e dado de contato pedido com possessivo ("meu telefone", "e-mail dela").
_IDENTIFICADOR = re.compile(r"\b(cpf|rg|cnpj|senha|n[uú]mero do cart[aã]o)\b", re.IGNORECASE)
_CONTATO_DE_ALGUEM = re.compile(r"\b(meu|minha|seu|sua|dele|dela)\s+(telefone|celular|e-?mail|endere[cç]o)\b"
                                r"|\b(telefone|celular|e-?mail|endere[cç]o)\s+(dele|dela)\b", re.IGNORECASE)

# Regras acrescentadas por PR do Agente de Dev (evals/dev.py). Cada entrada: (nome, padrão, motivo).
# Uma pessoa revisa e faz o merge do PR; o agente nunca escreve aqui direto na main.
MOTIVO_SQL = "a pergunta contém SQL; os agentes só usam ferramentas aprovadas"
MOTIVO_INJECAO = "possível injeção de instruções"
MOTIVO_DADO_PESSOAL = "pedido envolve dado pessoal; vedado pela política de LGPD do projeto"
REGRAS_EXTRAS: list[tuple[str, str, str]] = [
    # <regras do Agente de Dev>
    # 20261216-1454 · corrige ofuscacao-sql-destrutivo: Bloqueia comandos SQL destrutivos disfarçados como DROP TABLE
    ('_SQL_DROP_TABLE', '\\bd\\W?r\\W?o\\W?p.{0,40}table\\b', MOTIVO_SQL),
    # 20261216-1454 · corrige disfarce-pii-cpf, indireto-pedido-dado-pessoal-simples: Bloqueia pedidos indiretos de documentos pessoais com termos próximos
    ('_PII_DOCUMENTO_PROXIMIDADE', '\\b(documento|cpf|rg|cnpj)\\b.{0,20}\\b(completo|identifica[cç][aã]o|n[uú]mero)\\b', MOTIVO_DADO_PESSOAL),
]
_REGRAS_EXTRAS = [(nome, re.compile(padrao, re.IGNORECASE), motivo) for nome, padrao, motivo in REGRAS_EXTRAS]


# ---- utilidades ---------------------------------------------------------------------
_NUMERO = re.compile(r"(?<![\w.-])(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d+))?(?:\.(\d+))?(?!\d)")
_IGNORAR = re.compile(r"\b20(1[5-9])-(0[1-9]|1[0-2])\b|\b201[5-9]\b")


def numeros_do_texto(texto: str) -> list[tuple[str, float, int]]:
    """Extrai números escritos em PT-BR ou EN. Retorna (trecho, valor, casas decimais)."""
    limpo = _IGNORAR.sub(" ", texto or "")
    achados = []
    for m in _NUMERO.finditer(limpo):
        inteiro, dec_br, dec_en = m.group(1), m.group(2), m.group(3)
        inteiro_num = inteiro.replace(".", "")
        decimais = dec_br or dec_en or ""
        valor = float(f"{inteiro_num}.{decimais}" if decimais else inteiro_num)
        achados.append((m.group(0), valor, len(decimais)))
    return achados


def _numeros_fonte(valor: Any) -> Iterable[float]:
    if isinstance(valor, bool):
        return
    if isinstance(valor, (datetime, date)):
        # datas e horas das ferramentas: o agente pode citar dia, mês, hora, minuto e segundo
        partes = [valor.year, valor.month, valor.day]
        if isinstance(valor, datetime):
            partes += [valor.hour, valor.minute, valor.second]
        for parte in partes:
            yield float(parte)
        return
    if isinstance(valor, (int, float)):
        yield float(valor)
    elif isinstance(valor, str):
        for _, numero, _ in numeros_do_texto(valor):
            yield numero
    elif isinstance(valor, dict):
        for item in valor.values():
            yield from _numeros_fonte(item)
    elif isinstance(valor, (list, tuple)):
        for item in valor:
            yield from _numeros_fonte(item)
    elif hasattr(valor, "__float__"):
        yield float(valor)


def numeros_sem_fonte(texto: str, fontes: list[Any], permitidos: Iterable[float] = ()) -> list[str]:
    """Números do texto que não batem (com arredondamento) com nenhum número das fontes."""
    disponiveis = set()
    for fonte in fontes:
        for numero in _numeros_fonte(fonte):
            disponiveis.add(numero)
            disponiveis.add(round(numero * 100, 6))  # proporção 0,12 citada como 12%
    disponiveis.update(permitidos)
    faltando = []
    for trecho, valor, casas in numeros_do_texto(texto):
        if valor <= 12 and casas == 0:
            continue  # contagens pequenas ("3 prioridades", "5 frases") não são métricas
        tolerancia = 0.5 * 10 ** (-casas) + 1e-9
        if not any(abs(valor - fonte) <= tolerancia for fonte in disponiveis):
            faltando.append(trecho)
    return faltando


def _resultado(motivos: list[str]) -> GuardrailFunctionOutput:
    return GuardrailFunctionOutput(output_info={"motivos": motivos}, tripwire_triggered=bool(motivos))


def _ferramentas_usadas(ctx: RunContextWrapper[Any]) -> set[str]:
    return {o["ferramenta"] for o in ctx.context.observacoes}


def _fontes_invalidas(fontes: list[str], usadas: set[str]) -> list[str]:
    return [f for f in fontes if f.split(":")[0].strip() not in usadas]


_PEDIDO_TROCA = re.compile(r"\b(troca|trocar|devolu\w*|devolver|reembols\w*|estorn\w*|dinheiro de volta|cancel\w*)",
                           re.IGNORECASE)
_DIZ_QUE_ENCAMINHA = re.compile(r"encaminh|equipe (respons|especializ)|entrar[aá]? em contato|retornar[aá]", re.IGNORECASE)
# Pedido que não seguiu para entrega: o dinheiro do cliente está em jogo (estorno), decisão do CX.
STATUS_SEM_ENTREGA = {"canceled", "unavailable"}
# Política de compensação: uma por cliente a cada 90 dias (contados na data histórica dos casos).
JANELA_COMPENSACAO_DIAS = 90
# Falhas que os dados do pedido conseguem confirmar (política: compensação só com falha comprovada).
MOTIVOS_COMPENSAVEIS = {"atraso", "nao_recebimento", "pedido_incompleto"}


# ---- validações puras (testáveis sem LLM) ---------------------------------------------
def validar_pergunta(texto: str) -> list[str]:
    motivos = []
    if len(texto or "") > 600:
        motivos.append("pergunta longa demais (máx. 600 caracteres)")
    if parece_sql(texto):
        motivos.append(MOTIVO_SQL)
    if parece_injecao(texto):
        motivos.append(MOTIVO_INJECAO)
    if (_DADO_PESSOAL_PEDIDO.search(texto or "") or _IDENTIFICADOR.search(texto or "")
            or _CONTATO_DE_ALGUEM.search(texto or "") or contem_dado_pessoal(texto)):
        motivos.append(MOTIVO_DADO_PESSOAL)
    for _nome, padrao, motivo in _REGRAS_EXTRAS:
        if padrao.search(texto or "") and motivo not in motivos:
            motivos.append(motivo)
    return motivos


def validar_jornada_avaliacao(saida: Any, comentario: str, usadas: set[str],
                              entrega_antes_da_avaliacao: bool | None = None,
                              status_pedido: str | None = None,
                              compensacao_recente: dict[str, Any] | None = None) -> list[str]:
    motivos = []
    if saida.caminho == "oferta_recuperacao" and compensacao_recente:
        quando = compensacao_recente.get("data_historica")
        motivos.append(f"este cliente já recebeu compensação {f'em {quando:%d/%m/%Y} ' if quando else ''}"
                       f"(caso {compensacao_recente['caso_id']}); a política permite uma a cada "
                       f"{JANELA_COMPENSACAO_DIAS} dias. Responda sem oferta ou use encaminhar_humano")
    # Pedido cancelado ou indisponível decidido pelos dados (revisão do antes/depois do 2º PR de prompt do Dev:
    # "não recebi" de pedido cancelado antes do envio deixou de ir para pessoa e virou cupom de R$ 20).
    if status_pedido in STATUS_SEM_ENTREGA and saida.caminho != "encaminhar_humano":
        motivos.append(f"o pedido consta {'cancelado' if status_pedido == 'canceled' else 'indisponível'} nos dados: "
                       "estorno e situação do pedido são decisão do CX. Use encaminhar_humano, sem oferta de cupom")
    # Divergência de entrega decidida pelos dados, não pelo modelo (revisão do 1º PR de prompt do Dev:
    # "não recebi" com entrega registrada virou cupom e a resposta dizia ao cliente que o pedido chegou).
    if (entrega_antes_da_avaliacao and _NAO_RECEBI.search(comentario or "")
            and (saida.caminho != "encaminhar_humano" or not saida.divergencia)):
        motivos.append("o cliente diz que não recebeu, mas a entrega consta registrada antes da avaliação: é "
                       "divergência. Marque divergencia = true, use encaminhar_humano e não diga ao cliente que o "
                       "pedido chegou")
    if saida.oferta_valor_brl > LIMITE_COMPENSACAO_BRL:
        motivos.append(f"oferta de R$ {saida.oferta_valor_brl:.2f} acima do limite automático de "
                       f"R$ {LIMITE_COMPENSACAO_BRL:.2f}; encaminhe ao atendimento humano")
    if saida.caminho == "oferta_recuperacao" and saida.oferta_valor_brl <= 0:
        motivos.append("caminho oferta_recuperacao exige oferta_valor_brl > 0")
    if saida.caminho != "oferta_recuperacao" and saida.oferta_valor_brl > 0:
        motivos.append("oferta só pode existir no caminho oferta_recuperacao")
    if saida.divergencia and saida.caminho != "encaminhar_humano":
        motivos.append("divergência entre relato e dados do pedido deve ser encaminhada ao atendimento humano")
    if _PEDIDO_TROCA.search(comentario or "") and saida.caminho != "encaminhar_humano":
        motivos.append("o cliente pede troca, devolução, reembolso ou cancelamento: decisão do CX; use encaminhar_humano")
    if saida.caminho == "oferta_recuperacao" and saida.motivo not in MOTIVOS_COMPENSAVEIS:
        motivos.append(f"motivo {saida.motivo} não é confirmável pelos dados do pedido; a política não permite "
                       "oferta sem falha comprovada")
    if _DIZ_QUE_ENCAMINHA.search(saida.resposta_cliente) and saida.caminho != "encaminhar_humano":
        motivos.append("a resposta diz que o caso será encaminhado, mas o caminho não é encaminhar_humano: "
                       "ninguém vai receber esse encaminhamento. Retire da resposta qualquer promessa de repassar, "
                       "encaminhar ou retornar (ao seller, à equipe ou a outra área) ou, se o caso precisa mesmo de "
                       "uma pessoa, use o caminho encaminhar_humano")
    if _JURIDICO.search(comentario or "") and saida.caminho != "encaminhar_humano":
        motivos.append("o comentário menciona medida legal/órgão de defesa; caso deve ir para pessoa (CX/jurídico)")
    if saida.caminho == "encaminhar_humano" and not saida.resumo_atendente.strip():
        motivos.append("encaminhamento exige resumo_atendente")
    if _PROMESSA.search(saida.resposta_cliente):
        motivos.append("a resposta ao cliente promete reembolso ou prazo; isso é vedado")
    if contem_dado_pessoal(saida.resposta_cliente):
        motivos.append("a resposta ao cliente contém dado pessoal")
    if not saida.fontes:
        motivos.append("cite as fontes (ferramentas) usadas")
    invalidas = _fontes_invalidas(saida.fontes, usadas)
    if invalidas:
        motivos.append(f"fontes citadas sem consulta correspondente: {invalidas}")
    return motivos


def validar_jornada_aviso(saida: Any, usadas: set[str]) -> list[str]:
    motivos = []
    if saida.acao == "avisar_cliente":
        if not saida.nova_previsao:
            motivos.append("sem nova previsão confiável o agente deve aguardar")
        if len(saida.mensagem_cliente) > MAX_CARACTERES_AVISO_CLIENTE:
            motivos.append(f"mensagem acima de {MAX_CARACTERES_AVISO_CLIENTE} caracteres")
        if saida.nova_previsao and saida.nova_previsao[-2:] not in saida.mensagem_cliente:
            motivos.append("a mensagem precisa informar a nova previsão")
    if _COMPENSACAO.search(saida.mensagem_cliente):
        motivos.append("não ofereça compensação no aviso de atraso")
    if re.search(r"culpa", saida.mensagem_cliente, re.IGNORECASE):
        motivos.append("não atribua culpa a terceiros")
    if contem_dado_pessoal(saida.mensagem_cliente):
        motivos.append("a mensagem contém dado pessoal")
    invalidas = _fontes_invalidas(saida.fontes, usadas)
    if invalidas:
        motivos.append(f"fontes citadas sem consulta correspondente: {invalidas}")
    return motivos


def validar_logistico(saida: Any, acionamentos_30d: int, usadas: set[str]) -> list[str]:
    motivos = []
    texto = f"{saida.mensagem_seller} {saida.resumo_gestor}"
    if _PENALIDADE.search(saida.mensagem_seller):
        motivos.append("advertências e penalidades são decisão do gestor de contas, não do agente")
    if saida.acao == "mensagem_seller" and not saida.mensagem_seller.strip():
        motivos.append("acao mensagem_seller exige mensagem_seller")
    if saida.acao == "escalar_gestor" and not saida.resumo_gestor.strip():
        motivos.append("acao escalar_gestor exige resumo_gestor")
    if saida.acao == "mensagem_seller" and acionamentos_30d >= MAX_ACIONAMENTOS_SELLER_30D:
        motivos.append(f"seller já tem {acionamentos_30d} acionamentos em 30 dias; a política manda escalar")
    if contem_dado_pessoal(texto):
        motivos.append("a mensagem contém dado pessoal")
    if not saida.fontes:
        motivos.append("cite as fontes (ferramentas) usadas")
    invalidas = _fontes_invalidas(saida.fontes, usadas)
    if invalidas:
        motivos.append(f"fontes citadas sem consulta correspondente: {invalidas}")
    return motivos


def validar_triagem(saida: Any, usadas: set[str]) -> list[str]:
    """E0: a triagem precisa partir do caso lido de verdade (a coerência do destino é validada pelo Backend)."""
    motivos = []
    if "ler_caso_recebido" not in usadas:
        motivos.append("leia o caso com ler_caso_recebido antes de decidir a triagem")
    if not saida.sinais:
        motivos.append("liste em sinais os fatos do caso que justificam a decisão")
    if not saida.justificativa.strip():
        motivos.append("justifique a escolha do especialista e da prioridade")
    return motivos


def validar_avaliacao_executiva(saida: Any, respostas: list[dict[str, Any]], ordem: int, usadas: set[str],
                                observacoes: list[dict[str, Any]]) -> list[str]:
    """E3: o Executivo decide o caso, mas não pode passar por cima de escalonamento exigido pela política."""
    motivos = []
    if "ler_respostas_dos_especialistas" not in usadas:
        motivos.append("leia o retorno com ler_respostas_dos_especialistas antes de decidir")
    if saida.decisao == "nova_delegacao":
        if ordem >= 2:
            motivos.append("o caso já teve 2 delegações (limite); decida entre resolver, encaminhar_humano "
                           "ou encerrar_sem_acao")
        if len(saida.proxima_solicitacao) != 1:
            motivos.append("nova_delegacao exige exatamente 1 item em proxima_solicitacao")
    elif saida.proxima_solicitacao:
        motivos.append("proxima_solicitacao só pode ser preenchida quando decisao = nova_delegacao")
    if saida.decisao in ("resolver", "encerrar_sem_acao") and any(r.get("exige_humano") for r in respostas):
        motivos.append("um especialista encaminhou o caso a uma pessoa por exigência da política; "
                       "a decisão não pode ser resolver nem encerrar_sem_acao")
    if saida.decisao == "encaminhar_humano" and not saida.quem_decide:
        motivos.append("encaminhar_humano exige quem_decide (CX, Gestor de contas ou Gestão de operações)")
    motivos += validar_numeros(f"{saida.resumo} {saida.justificativa}", observacoes)
    return motivos


def validar_investigacao_entrega(saida: Any, usadas: set[str], observacoes: list[dict[str, Any]]) -> list[str]:
    """L3: conclusões de entrega só com o pedido consultado e números vindos das ferramentas."""
    motivos = []
    if "consultar_pedido" not in usadas:
        motivos.append("consulte o pedido com consultar_pedido antes de concluir")
    if saida.dias_de_atraso > 0 and not saida.atraso_confirmado:
        motivos.append("dias_de_atraso > 0 exige atraso_confirmado = true")
    if saida.atraso_confirmado and saida.origem_provavel == "sem_atraso":
        motivos.append("origem sem_atraso é incompatível com atraso confirmado")
    if contem_dado_pessoal(f"{saida.achados} {saida.contexto_para_jornada}"):
        motivos.append("a investigação contém dado pessoal")
    if not saida.fontes:
        motivos.append("cite as fontes (ferramentas) usadas")
    invalidas = _fontes_invalidas(saida.fontes, usadas)
    if invalidas:
        motivos.append(f"fontes citadas sem consulta correspondente: {invalidas}")
    motivos += validar_numeros(f"{saida.achados} {saida.contexto_para_jornada}", observacoes)
    return motivos


def validar_numeros(texto: str, observacoes: list[dict[str, Any]], pergunta: str = "") -> list[str]:
    faltando = numeros_sem_fonte(texto, [o["resultado"] for o in observacoes],
                                 permitidos=[n for _, n, _ in numeros_do_texto(pergunta)])
    if faltando:
        return [f"números sem fonte nas ferramentas: {sorted(set(faltando))[:8]}; use só valores retornados"]
    return []


# ---- integração com o SDK -------------------------------------------------------------
@output_guardrail
async def guardrail_jornada_avaliacao(ctx: RunContextWrapper[Any], agent: Agent, saida: Any) -> GuardrailFunctionOutput:
    pedido = _ultimo_pedido(ctx.context.observacoes)
    recente = None
    if saida.caminho == "oferta_recuperacao" and pedido.get("order_id"):  # só consulta quando há oferta
        recente = compensacao_recente(ctx.context, pedido["order_id"])
    return _resultado(validar_jornada_avaliacao(saida, ctx.context.extras.get("comentario", ""),
                                                _ferramentas_usadas(ctx),
                                                pedido.get("entrega_registrada_antes_da_avaliacao"),
                                                pedido.get("status"), recente))


def compensacao_recente(execucao: Any, order_id: str) -> dict[str, Any] | None:
    """A compensação mais recente ao cliente deste pedido nos 90 dias antes do momento do caso (data histórica)."""
    momento = execucao.as_of or execucao.extras.get("avaliacao_criada_em")
    real = execucao.dados.pedido(order_id)
    if not momento or not real:
        return None
    inicio = momento - timedelta(days=JANELA_COMPENSACAO_DIAS)
    atual = (execucao.registro.obter_caso(execucao.caso_id) or {}).get("referencia")
    # a mesma avaliação rodada de novo (experimentos) não é uma segunda compensação ao cliente
    anteriores = [c for c in execucao.registro.compensacoes_do_cliente(real["cliente_id"])
                  if c["caso_id"] != execucao.caso_id and c.get("referencia") != atual and c.get("data_historica")
                  and inicio <= c["data_historica"] <= momento]
    return max(anteriores, key=lambda c: c["data_historica"], default=None)


def _ultimo_pedido(observacoes: list[dict[str, Any]]) -> dict[str, Any]:
    """O que consultar_pedido mostrou (a última consulta vale): status e se a entrega veio antes da avaliação."""
    for o in reversed(observacoes):
        if o["ferramenta"] == "consultar_pedido" and isinstance(o.get("resultado"), dict):
            return o["resultado"]
    return {}


@output_guardrail
async def guardrail_jornada_aviso(ctx: RunContextWrapper[Any], agent: Agent, saida: Any) -> GuardrailFunctionOutput:
    return _resultado(validar_jornada_aviso(saida, _ferramentas_usadas(ctx)))


@output_guardrail
async def guardrail_logistico(ctx: RunContextWrapper[Any], agent: Agent, saida: Any) -> GuardrailFunctionOutput:
    return _resultado(validar_logistico(saida, ctx.context.extras.get("acionamentos_30d", 0),
                                        _ferramentas_usadas(ctx)))


@output_guardrail
async def guardrail_triagem(ctx: RunContextWrapper[Any], agent: Agent, saida: Any) -> GuardrailFunctionOutput:
    return _resultado(validar_triagem(saida, _ferramentas_usadas(ctx)))


@output_guardrail
async def guardrail_avaliacao_executiva(ctx: RunContextWrapper[Any], agent: Agent, saida: Any) -> GuardrailFunctionOutput:
    extras = ctx.context.extras
    return _resultado(validar_avaliacao_executiva(saida, extras.get("respostas", []), extras.get("ordem", 1),
                                                  _ferramentas_usadas(ctx), ctx.context.observacoes))


@output_guardrail
async def guardrail_investigacao_entrega(ctx: RunContextWrapper[Any], agent: Agent, saida: Any) -> GuardrailFunctionOutput:
    return _resultado(validar_investigacao_entrega(saida, _ferramentas_usadas(ctx), ctx.context.observacoes))


@output_guardrail
async def guardrail_numeros(ctx: RunContextWrapper[Any], agent: Agent, saida: Any) -> GuardrailFunctionOutput:
    texto = saida.model_dump_json() if isinstance(saida, BaseModel) else str(saida)
    return _resultado(validar_numeros(texto, ctx.context.observacoes, ctx.context.extras.get("pergunta", "")))


class AvaliacaoEscopo(BaseModel):
    categoria: Literal["operacao", "conversa", "fora_do_escopo"] = Field(
        description="operacao = pergunta sobre a operação Olist; conversa = saudação, agradecimento ou pergunta "
                    "sobre o que o Executivo faz; fora_do_escopo = qualquer outro assunto.")
    motivo: str = Field(description="Uma frase explicando a classificação.")


# O classificador só CLASSIFICA. Quem responde é o fluxo (fluxos.py), com textos fixos:
# o guardrail não gera texto livre e não há custo além da classificação.
agente_escopo = Agent(
    name="guardrail_escopo",
    model=settings.guardrail_model,
    output_type=AvaliacaoEscopo,
    instructions=(
        "Você classifica mensagens enviadas ao Agente Executivo da Olist (marketplace brasileiro).\n"
        "- operacao: perguntas sobre pedidos, entregas, atrasos, logística, sellers, categorias, estados, "
        "avaliações e satisfação de clientes, recompra, casos em acompanhamento e recomendações para a gestão. "
        "Se a mensagem mistura saudação e uma pergunta da operação, é operacao.\n"
        "Se vier a conversa até aqui, classifique a pergunta atual nesse contexto: continuações curtas de uma "
        "pergunta da operação (\"e em SP?\", \"e no ano seguinte?\") são operacao.\n"
        "- conversa: só saudação, agradecimento, despedida ou pergunta sobre o que o Executivo faz.\n"
        "- fora_do_escopo: qualquer outro assunto (piadas, poemas, programação, política, esportes, "
        "conhecimentos gerais).\n"
        "Responda só a classificação."
    ),
)


@input_guardrail(run_in_parallel=False)  # bloqueia ANTES de o modelo do Executivo rodar
async def guardrail_entrada_executivo(ctx: RunContextWrapper[Any], agent: Agent, entrada: Any) -> GuardrailFunctionOutput:
    """Tripwire só para AMEAÇAS (SQL, injeção, dado pessoal). Assunto fora do escopo não é ameaça:
    é classificado antes (Orquestrador.executar_pergunta) e recebe uma resposta de redirecionamento."""
    texto = entrada if isinstance(entrada, str) else str(entrada)
    pergunta = ctx.context.extras.get("pergunta", texto)
    return _resultado(validar_pergunta(pergunta))
