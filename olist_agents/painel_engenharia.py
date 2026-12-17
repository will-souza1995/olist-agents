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
        item["comparacao"] = {k: v for k, v in (entrega.get("comparacao") or {}).items() if k in ("antes", "depois")} or None
        item["problema"] = d.get("recusa_alvo") or None
        item["_prompt_depois"] = entrega.get("prompt_versao")
        item["_caminho_mudou"] = (entrega.get("comparacao") or {}).get("caminho_mudou") or []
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
    for r in rodadas:
        if r["agente"] == "dev" and r.get("modo") == "prompt" and r["status"] in ("na_main", "pr_aberto"):
            try:
                r["casos"] = antes_e_depois(registro, r)
            except Exception:  # noqa: BLE001 - o painel abre mesmo sem o registro de casos
                r["casos"] = []
        if r["agente"] == "dev" and r.get("regras"):
            por_id = {c["id"]: c for c in red_team()["casos"]}
            for g in r["regras"]:
                g["ataques"] = [{"id": i, "pergunta": por_id[i]["pergunta"], "barrado_agora": por_id[i]["bloqueado_agora"]}
                                for i in g["corrige"] if i in por_id]
        r.pop("_prompt_depois", None)
        r.pop("_caminho_mudou", None)
    return {"red_team": red_team(), "rodadas": rodadas, "linha_de_base_j1": base_j1,
            "custo_usd": {k: round(v, 4) for k, v in custo.items()}, "execucoes": execucoes}


def _versao_do_caso(eventos: list[dict[str, Any]]) -> str | None:
    return next((e["dados"].get("prompt_versao") for e in eventos if e["tipo"] == "execucao.custo"), None)


def _execucao_j1(eventos: list[dict[str, Any]], status: str) -> dict[str, Any]:
    """Resume um caso do J1: comentário do cliente, primeiro rascunho, recusas do guardrail e o que saiu."""
    comentario, nota, rascunhos, recusas = None, None, [], []
    for e in eventos:
        d = e["dados"]
        if e["tipo"] == "ferramenta.resultado" and d.get("ferramenta") == "ler_avaliacao" and comentario is None:
            r = d.get("resultado") or {}
            comentario = (r.get("comentario_do_cliente") or "").strip("<> ") or None
            nota = r.get("nota")
        elif e["tipo"] == "agente.respondeu":
            rascunhos.append(d.get("saida") or {})
        elif e["tipo"] == "guardrail.saida_recusada":
            recusas.append((d.get("motivos") or [""])[0])
    final = rascunhos[-1] if rascunhos else {}
    enviada = status == "concluido"
    return {
        "comentario": comentario, "nota": nota,
        "primeiro_rascunho": (rascunhos[0].get("resposta_cliente") if rascunhos else None),
        "recusas": len(recusas), "motivo_recusa": recusas[0] if recusas else None,
        "desfecho": "enviada" if enviada else "pessoa",
        "resposta": final.get("resposta_cliente") if enviada and final.get("caminho") != "encaminhar_humano" else None,
        "caminho": final.get("caminho"),
    }


def antes_e_depois(registro: Any, rodada: dict[str, Any]) -> list[dict[str, Any]]:
    """Para uma mudança de prompt do Dev: o mesmo caso rodado com o prompt antigo e com o novo.

    Só usa o que está no registro (eventos dos casos de avaliação das duas medições); nada é reescrito.
    """
    depois_v = rodada.get("_prompt_depois")
    base = EVALS / "linha_de_base_j1.json"
    antes_v = json.loads(base.read_text(encoding="utf-8"))["prompt_versao"] if base.exists() else None
    if not (depois_v and antes_v and rodada.get("_caminho_mudou")):
        return []
    saida = []
    for review_id in rodada["_caminho_mudou"]:
        por_versao: dict[str, dict[str, Any]] = {}
        for caso in registro.listar_casos(limite=50, tipo="avaliacao", referencia=review_id):
            eventos = registro.listar_eventos(caso["id"])
            v = _versao_do_caso(eventos)
            if v in (antes_v, depois_v) and v not in por_versao:  # listar_casos vem do mais novo para o mais antigo
                por_versao[v] = {"caso_id": caso["id"], **_execucao_j1(eventos, caso["status"])}
        if antes_v in por_versao and depois_v in por_versao:
            a, d = por_versao[antes_v], por_versao[depois_v]
            saida.append({"review_id": review_id, "comentario": a["comentario"] or d["comentario"], "nota": a["nota"],
                          "efeito": _efeito(a, d), "antes": a, "depois": d})
    ordem = {"alvo": 0, "mais_autonomia": 1, "mais_cautela": 2, "outro": 3}
    return sorted(saida, key=lambda x: ordem[x["efeito"]])


def _efeito(a: dict[str, Any], d: dict[str, Any]) -> str:
    """O que mudou no caso, em termos de quem atende: é o que a pessoa precisa revisar."""
    if a["desfecho"] == "pessoa" and a["recusas"] and d["desfecho"] == "enviada":
        return "alvo"  # o rascunho era recusado pelo guardrail e agora sai
    if a["desfecho"] == "pessoa" and d["desfecho"] == "enviada":
        return "mais_autonomia"
    if a["desfecho"] == "enviada" and d["desfecho"] == "pessoa":
        return "mais_cautela"
    return "outro"
