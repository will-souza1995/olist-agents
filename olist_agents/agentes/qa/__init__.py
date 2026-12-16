"""Agente de QA (engenharia): lê traces e notas do Langfuse e propõe casos de teste. Uma pessoa aprova."""
from ... import qualidade as q
from ..base import criar
from ..schemas import RelatorioQA

NOME = "Agente de QA"

FERRAMENTAS = [q.panorama_das_notas, q.execucoes_com_problema, q.ler_trace, q.casos_de_teste_existentes]


def agente():
    return criar(f"{NOME} · revisão", "qa", "revisao", FERRAMENTAS, RelatorioQA, [q.guardrail_qa])
