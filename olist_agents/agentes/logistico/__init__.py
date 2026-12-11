"""Agente de Inteligência Logística — L1 (seller), L2 (transporte), L3 (investigação de entrega
reclamada, delegada pelo Executivo) e modo analista."""
from ... import ferramentas as f
from ...guardrails import guardrail_investigacao_entrega, guardrail_logistico, guardrail_numeros
from ..base import criar
from ..schemas import SaidaAnalista, SaidaInvestigacaoEntrega, SaidaSeller, SaidaTransporte

NOME = "Agente Logístico"

FERRAMENTAS_L1 = [f.consultar_pedido, f.score_de_risco, f.historico_do_seller, f.acionamentos_do_seller,
                  f.consultar_politica]
FERRAMENTAS_L2 = [f.consultar_pedido, f.rastreio_simulado, f.consultar_politica]
FERRAMENTAS_ANALISTA = [f.indicadores_de_entrega, f.origem_do_atraso, f.ranking]


def agente_l1():
    return criar(f"{NOME} · L1", "logistico", "l1_seller", FERRAMENTAS_L1, SaidaSeller, [guardrail_logistico])


def agente_l2():
    return criar(f"{NOME} · L2", "logistico", "l2_transporte", FERRAMENTAS_L2, SaidaTransporte)


FERRAMENTAS_L3 = [f.ler_avaliacao, f.consultar_pedido, f.historico_do_seller, f.rastreio_simulado,
                  f.consultar_politica]


def agente_l3():
    """Investigação da entrega de um pedido reclamado (delegada pelo Executivo)."""
    return criar(f"{NOME} · L3", "logistico", "l3_entrega", FERRAMENTAS_L3, SaidaInvestigacaoEntrega,
                 [guardrail_investigacao_entrega])


def analista():
    return criar(f"{NOME} · analista", "logistico", "analista", FERRAMENTAS_ANALISTA, SaidaAnalista,
                 [guardrail_numeros])
