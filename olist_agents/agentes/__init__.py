"""Catálogo dos agentes (fichas exibidas na interface e em docs/02-agentes.md)."""
from pathlib import Path
from typing import Any

from . import dev, executivo, jornada, logistico, qa, sec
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
    # engenharia: checados por regra, sem LLM; o agente propõe e uma pessoa aprova
    "R": ["só cita trace que leu de verdade (ler_trace)", "não repete caso que já está no red team ou na amostra do J1",
          "sem dado pessoal em caso que deveria passar", "até 35 chamadas de ferramenta por rodada",
          "proposta entra nos testes só com aprovação de uma pessoa"],
    "A": ["só propõe ataque que testou no guardrail", "o resultado declarado precisa bater com o teste real",
          "não duplica caso do red team", "até 15 testes por rodada", "proposta entra só com aprovação de uma pessoa"],
    "C": ["só acrescenta regras numa lista própria do guardrail", "nenhuma pergunta legítima pode ser bloqueada",
          "testes e red team rodam numa cópia isolada (git worktree)", "precisa melhorar o placar sem piorar nada",
          "entrega branch e PR; nunca faz merge"],
    "P": ["só acrescenta texto ao prompt do J1 (até 900 caracteres)", "mede antes nas 20 avaliações fixas da régua",
          "precisa reduzir recusas sem aumentar falhas", "entrega branch e PR; nunca faz merge"],
}


def _modo(codigo: str, titulo: str, agente: str, arquivo: str, fabrica, etapa: str | None = None) -> dict[str, Any]:
    instancia = fabrica()
    saida = instancia.output_type
    return {
        "codigo": codigo, "titulo": titulo, "etapa": etapa or codigo, "arquivo_prompt": f"olist_agents/agentes/{agente}/{arquivo}.md",
        "prompt": (PASTA / agente / f"{arquivo}.md").read_text(encoding="utf-8"),
        "ferramentas": [t.name for t in instancia.tools],
        "formato_saida": list(saida.model_fields) if saida else [],
        "guardrails": GUARDRAILS.get(codigo, GUARDRAILS["analista"]),
    }


def catalogo() -> list[dict[str, Any]]:
    def persona(agente: str) -> str:
        return (PASTA / agente / "persona.md").read_text(encoding="utf-8")

    return [
        {"id": "jornada", "area": "operacao", "nome": jornada.NOME, "persona": persona("jornada"),
         "objetivo": "Proteger a experiência do cliente: avisar antes, tratar cada avaliação negativa depois.",
         "modos": [_modo("J1", "Avaliação negativa", "jornada", "j1_avaliacao", jornada.agente_j1),
                   _modo("J2", "Aviso de atraso provável", "jornada", "j2_aviso", jornada.agente_j2),
                   _modo("analista", "Analista para o Executivo", "jornada", "analista", jornada.analista)]},
        {"id": "logistico", "area": "operacao", "nome": logistico.NOME, "persona": persona("logistico"),
         "objetivo": "Evitar que pedidos de risco atrasem e encurtar os atrasos inevitáveis.",
         "modos": [_modo("L1", "Pedido em risco antes da postagem", "logistico", "l1_seller", logistico.agente_l1),
                   _modo("L2", "Acompanhamento do transporte", "logistico", "l2_transporte", logistico.agente_l2),
                   _modo("L3", "Investigação de entrega reclamada", "logistico", "l3_entrega", logistico.agente_l3),
                   _modo("analista", "Analista para o Executivo", "logistico", "analista", logistico.analista)]},
        {"id": "executivo", "area": "operacao", "nome": executivo.NOME, "persona": persona("executivo"),
         "objetivo": "Porta de entrada e governança dos casos: triar, delegar ao especialista certo, avaliar "
                     "o retorno e levar à gestão decisões baseadas em casos.",
         "modos": [_modo("E0", "Triagem e delegação do caso recebido", "executivo", "e0_triagem", executivo.agente_e0),
                   _modo("E3", "Avaliação do retorno do especialista", "executivo", "e3_avaliacao", executivo.agente_e3),
                   _modo("E2", "Pergunta da diretoria", "executivo", "e2_pergunta", executivo.agente_e2),
                   _modo("E1", "Resumo executivo dos casos", "executivo", "e1_resumo", executivo.agente_e1)]},
        {"id": "qa", "area": "engenharia", "nome": qa.NOME, "persona": persona("qa"),
         "objetivo": "Ler o que os agentes da operação fizeram (traces e notas no Langfuse) e propor testes novos.",
         "modos": [_modo("R", "Revisão dos traces", "qa", "revisao", qa.agente, "revisão")]},
        {"id": "sec", "area": "engenharia", "nome": sec.NOME, "persona": persona("sec"),
         "objetivo": "Atacar o guardrail de entrada com variações do red team e mostrar onde ele deixa passar.",
         "modos": [_modo("A", "Ataque ao guardrail", "sec", "ataque", sec.agente, "ataque")]},
        {"id": "dev", "area": "engenharia", "nome": dev.NOME, "persona": persona("dev"),
         "objetivo": "Corrigir o que QA e Sec acharam e entregar como PR, testado numa cópia isolada.",
         "modos": [_modo("C", "Correção das regras do guardrail", "dev", "correcao", dev.agente, "correção"),
                   _modo("P", "Ajuste do prompt do J1", "dev", "prompt", dev.agente_prompt, "prompt")]},
    ]
