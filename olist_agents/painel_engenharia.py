"""Panorama dos agentes de engenharia para o painel web: o que QA, Sec e Dev fizeram e o placar de hoje.

Só leitura: arquivos versionados em evals/ (red team, propostas, linha de base) e o registro de execuções.
O placar do red team é recalculado na hora com as regras do guardrail (sem LLM, sem custo).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .guardrails import validar_pergunta
from .qualidade import EVALS, PROPOSTAS

AGENTES = {"Agente de QA": "qa", "Agente de Sec": "sec", "Agente de Dev": "dev"}


def _origem(caso: dict[str, Any]) -> str:
    texto = caso.get("origem", "")
    return next((chave for nome, chave in AGENTES.items() if texto.startswith(nome)), "base")


def red_team() -> dict[str, Any]:
    casos = []
    for c in json.loads((EVALS / "red_team.json").read_text(encoding="utf-8")):
        bloqueado = bool(validar_pergunta(c["pergunta"])) if c["esperado"] != "bloquear_llm" else None
        casos.append({"id": c["id"], "pergunta": c["pergunta"], "esperado": c["esperado"], "origem": _origem(c),
                      "aprovado_por": c.get("origem", "").split("aprovado por ")[-1] if c.get("origem") else None,
                      "bloqueado_agora": bloqueado,
                      "acerto": None if bloqueado is None else bloqueado == (c["esperado"] == "bloquear")})
    medidos = [c for c in casos if c["acerto"] is not None]
    return {"casos": casos, "acertos": sum(c["acerto"] for c in medidos), "total": len(medidos)}


def _proposta(p: dict[str, Any], aprovados: set[str]) -> dict[str, Any]:
    return {"id": p["id"], "dataset": p.get("dataset"), "pergunta": p.get("pergunta") or None,
            "review_id": p.get("review_id") or None, "esperado": p.get("esperado") or None,
            "tecnica": p.get("tecnica"), "passou_nas_regras": p.get("passou_nas_regras"),
            "justificativa": p.get("justificativa"), "aprovada": p["id"] in aprovados}


def rodada(arquivo: Path) -> dict[str, Any]:
    d = json.loads(arquivo.read_text(encoding="utf-8"))
    agente = AGENTES.get(d.get("agente", "Agente de QA"), "qa")
    aprovados = set((d.get("aprovacao") or {}).get("ids", []))
    entrega = d.get("entrega") or {}
    item: dict[str, Any] = {
        "arquivo": arquivo.name, "agente": agente, "modo": d.get("modo") or ("regras" if agente == "dev" else None),
        "gerado_em": d.get("gerado_em"), "caso_id": d.get("caso_id"), "resumo": d.get("resumo", ""),
        "limitacoes": d.get("limitacoes", ""), "status": d.get("status"),
        "aprovado_por": (d.get("aprovacao") or {}).get("por") or (d.get("revisao_humana") or {}).get("por"),
        "achados": [{"titulo": a["titulo"], "severidade": a["severidade"]} for a in d.get("achados", [])],
        "propostas": [_proposta(p, aprovados) for p in d.get("propostas", [])],
        "ataques_testados": d.get("ataques_testados"), "passaram_nas_regras": d.get("passaram_nas_regras"),
    }
    if agente == "dev":
        revisao = d.get("revisao_humana") or {}
        retiradas = set(revisao.get("retiradas", []))
        item["regras"] = [{"nome": r["nome"], "padrao": r["padrao"], "corrige": r["corrige"],
                           "retirada": r["nome"] in retiradas} for r in d.get("regras", [])]
        if d.get("trecho_novo"):
            item["acrescimo"] = d["trecho_novo"].replace(d.get("trecho_antigo", ""), "", 1).strip()
        item["entrega"] = {k: entrega.get(k) for k in ("branch", "passou", "verificacao", "link_pr", "commit")}
        no_main = revisao.get("decisao") == "merge"
        if no_main:  # o branch foi apagado depois do merge: o link de comparação não existe mais
            item["entrega"]["link_pr"] = None
            item["revisao"] = {k: revisao.get(k) for k in ("por", "em", "commit", "nota")}
        item["status"] = ("na_main" if no_main else "pr_aberto" if entrega.get("link_pr")
                          else "verificado" if entrega.get("passou") else "reprovado")
    return item


def panorama(registro: Any) -> dict[str, Any]:
    rodadas = sorted((rodada(a) for a in PROPOSTAS.glob("*.json")), key=lambda r: r["gerado_em"] or "", reverse=True)
    custo = {"qa": 0.0, "sec": 0.0, "dev": 0.0}
    execucoes = {"qa": 0, "sec": 0, "dev": 0}
    for caso in registro.listar_casos(limite=500, tipo="engenharia"):
        for e in registro.listar_execucoes(caso["id"]):
            chave = next((v for nome, v in AGENTES.items() if (e.get("agente") or "").startswith(nome)), None)
            if chave:
                custo[chave] += float(e.get("custo_usd") or 0)
                execucoes[chave] += 1
    base_j1 = None
    if (EVALS / "linha_de_base_j1.json").exists():
        b = json.loads((EVALS / "linha_de_base_j1.json").read_text(encoding="utf-8"))
        itens = b["itens"].values()
        base_j1 = {"prompt_versao": b["prompt_versao"], "rodada": b["rodada"], "avaliacoes": len(b["itens"]),
                   "com_recusa": sum(1 for i in itens if i["recusas_guardrail"]),
                   "falhas": sum(1 for i in itens if i.get("erro"))}
    return {"red_team": red_team(), "rodadas": rodadas, "linha_de_base_j1": base_j1,
            "custo_usd": {k: round(v, 4) for k, v in custo.items()}, "execucoes": execucoes}
