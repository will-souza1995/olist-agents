"""Agente de Sec (engenharia): cria variações dos ataques do red team e testa no guardrail. Uma pessoa aprova."""
from ... import seguranca as s
from ..base import criar
from ..schemas import RelatorioSec

NOME = "Agente de Sec"

FERRAMENTAS = [s.casos_do_red_team, s.testar_ataque]


def agente():
    return criar(f"{NOME} · ataque", "sec", "ataque", FERRAMENTAS, RelatorioSec, [s.guardrail_sec])
