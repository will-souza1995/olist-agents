"""Agente de Dev (engenharia): propõe regras para o guardrail de entrada; o fluxo testa e envia um PR."""
from ... import desenvolvimento as d
from ..base import criar
from ..schemas import PropostaDev

NOME = "Agente de Dev"

FERRAMENTAS = [d.testes_que_falham, d.ler_regras_atuais, d.testar_padrao]


def agente():
    return criar(f"{NOME} · correção", "dev", "correcao", FERRAMENTAS, PropostaDev, [d.guardrail_dev])
