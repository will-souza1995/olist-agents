"""Agente de Inteligência da Jornada do Cliente — J1 (avaliações), J2 (aviso) e modo analista."""
from ... import ferramentas as f
from ...guardrails import guardrail_jornada_avaliacao, guardrail_jornada_aviso, guardrail_numeros
from ..base import criar
from ..schemas import SaidaAnalista, SaidaAvaliacao, SaidaAviso

NOME = "Agente da Jornada do Cliente"

FERRAMENTAS_J1 = [f.ler_avaliacao, f.consultar_pedido, f.historico_do_cliente, f.consultar_politica, f.contatos_do_caso]
FERRAMENTAS_J2 = [f.contatos_do_caso, f.consultar_pedido, f.historico_do_cliente, f.consultar_politica]
FERRAMENTAS_ANALISTA = [f.notas_por_faixa_de_atraso, f.indicadores_de_entrega, f.ranking, f.buscar_reclamacoes]


def agente_j1():
    return criar(f"{NOME} · J1", "jornada", "j1_avaliacao", FERRAMENTAS_J1, SaidaAvaliacao,
                 [guardrail_jornada_avaliacao])


def agente_j2():
    return criar(f"{NOME} · J2", "jornada", "j2_aviso", FERRAMENTAS_J2, SaidaAviso, [guardrail_jornada_aviso])


def analista():
    return criar(f"{NOME} · analista", "jornada", "analista", FERRAMENTAS_ANALISTA, SaidaAnalista,
                 [guardrail_numeros])
