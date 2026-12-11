"""Catálogo dos agentes (fichas exibidas na interface e em docs/02-agentes.md)."""
from pathlib import Path
from typing import Any

from . import executivo, jornada, logistico
from .base import PASTA

GUARDRAILS = {
    "J1": ["compensação ≤ R$ 20 sem aprovação", "divergência/risco jurídico → pessoa",
           "sem promessa de reembolso ou prazo", "sem dado pessoal", "fontes consultadas de verdade"],
    "J2": ["só avisa com nova previsão", "até 400 caracteres", "sem compensação", "sem culpar terceiros"],
    "L1": ["sem advertência/penalidade", "limite de 3 acionamentos em 30 dias", "sem dado pessoal",
           "fontes consultadas de verdade"],
    "L2": ["saída estruturada"],
    "E1": ["todo número precisa existir nas ferramentas"],
    "E2": ["bloqueia SQL, injeção, dado pessoal e fora do escopo (classificador barato, gpt-4o-mini)",
           "todo número precisa existir nas ferramentas"],
    "E0": ["precisa ler o caso antes de decidir", "sinais e justificativa obrigatórios",
           "Backend valida a delegação contra a matriz de competências (1 correção; depois, pessoa)",
           "pergunta ao especialista sem dado pessoal nem instrução copiada do cliente"],
    "E3": ["não resolve nem encerra se a política exige decisão humana",
           "máximo de 2 delegações por caso", "encaminhamento exige quem decide",
           "todo número precisa existir no retorno dos especialistas"],
    "L3": ["pedido consultado obrigatoriamente", "atraso só com dados que o confirmem",
           "sem dado pessoal", "números e fontes conferidos"],
    "analista": ["todo número precisa existir nas ferramentas"],
}


def _modo(codigo: str, titulo: str, agente: str, arquivo: str, fabrica) -> dict[str, Any]:
    instancia = fabrica()
    saida = instancia.output_type
    return {
        "codigo": codigo, "titulo": titulo, "arquivo_prompt": f"olist_agents/agentes/{agente}/{arquivo}.md",
        "prompt": (PASTA / agente / f"{arquivo}.md").read_text(encoding="utf-8"),
        "ferramentas": [t.name for t in instancia.tools],
        "formato_saida": list(saida.model_fields) if saida else [],
        "guardrails": GUARDRAILS.get(codigo, GUARDRAILS["analista"]),
    }


def catalogo() -> list[dict[str, Any]]:
    def persona(agente: str) -> str:
        return (PASTA / agente / "persona.md").read_text(encoding="utf-8")

    return [
        {"id": "jornada", "nome": jornada.NOME, "persona": persona("jornada"),
         "objetivo": "Proteger a experiência do cliente: avisar antes, tratar cada avaliação negativa depois.",
         "modos": [_modo("J1", "Avaliação negativa", "jornada", "j1_avaliacao", jornada.agente_j1),
                   _modo("J2", "Aviso de atraso provável", "jornada", "j2_aviso", jornada.agente_j2),
                   _modo("analista", "Analista para o Executivo", "jornada", "analista", jornada.analista)]},
        {"id": "logistico", "nome": logistico.NOME, "persona": persona("logistico"),
         "objetivo": "Evitar que pedidos de risco atrasem e encurtar os atrasos inevitáveis.",
         "modos": [_modo("L1", "Pedido em risco antes da postagem", "logistico", "l1_seller", logistico.agente_l1),
                   _modo("L2", "Acompanhamento do transporte", "logistico", "l2_transporte", logistico.agente_l2),
                   _modo("L3", "Investigação de entrega reclamada", "logistico", "l3_entrega", logistico.agente_l3),
                   _modo("analista", "Analista para o Executivo", "logistico", "analista", logistico.analista)]},
        {"id": "executivo", "nome": executivo.NOME, "persona": persona("executivo"),
         "objetivo": "Porta de entrada e governança dos casos: triar, delegar ao especialista certo, avaliar "
                     "o retorno e levar à gestão decisões baseadas em casos.",
         "modos": [_modo("E0", "Triagem e delegação do caso recebido", "executivo", "e0_triagem", executivo.agente_e0),
                   _modo("E3", "Avaliação do retorno do especialista", "executivo", "e3_avaliacao", executivo.agente_e3),
                   _modo("E2", "Pergunta da diretoria", "executivo", "e2_pergunta", executivo.agente_e2),
                   _modo("E1", "Resumo executivo dos casos", "executivo", "e1_resumo", executivo.agente_e1)]},
    ]
