"""Agente de Dev (engenharia): propõe regras para o guardrail de entrada; o fluxo testa e envia um PR."""
from ... import desenvolvimento as d
from ... import desenvolvimento_prompt as dp
from ..base import criar
from ..schemas import PropostaDev, PropostaPrompt

NOME = "Agente de Dev"

FERRAMENTAS = [d.testes_que_falham, d.ler_regras_atuais, d.testar_padrao]


def agente():
    return criar(f"{NOME} · correção", "dev", "correcao", FERRAMENTAS, PropostaDev, [d.guardrail_dev])


FERRAMENTAS_PROMPT = [dp.recusas_do_j1, dp.ler_prompt_j1, dp.simular_edicao]


def agente_prompt():
    return criar(f"{NOME} · prompt", "dev", "prompt", FERRAMENTAS_PROMPT, PropostaPrompt, [dp.guardrail_dev_prompt])
