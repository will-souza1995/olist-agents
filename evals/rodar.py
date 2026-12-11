"""Avaliação do protótipo (Fase 3): acurácia, escalonamento, guardrails, custo e latência.

    python evals/rodar.py red-team                       # grátis: só as regras determinísticas
    python evals/rodar.py red-team --llm --confirm       # + classificador de escopo (gpt-4o-mini, ~US$ 0,001)
    python evals/rodar.py j1 --limite 10                 # mostra a estimativa de custo e sai
    python evals/rodar.py j1 --limite 10 --confirm       # roda o J1 de verdade nas 10 primeiras da amostra
    python evals/rodar.py e2 --confirm                   # perguntas da diretoria com gabarito numérico

Os casos rodados ficam no registro (olist_ops) como qualquer outro caso, com criado_por
"avaliacao-automatica"; o relatório vai para evals/resultados/. Casos já tratados são
reaproveitados (não pagam de novo).
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from olist_agents.config import settings  # noqa: E402
from olist_agents.guardrails import numeros_do_texto, validar_pergunta  # noqa: E402

PASTA = Path(__file__).parent
RESULTADOS = PASTA / "resultados"
USUARIO = "avaliacao-automatica"
# Estimativas por caso, medidas nos testes com modelo roteirizado e na tabela de preços.
CUSTO_ESTIMADO = {"j1": 0.008, "e2": 0.035}


def _salvar(modo: str, dados: dict, linhas_md: list[str]) -> None:
    RESULTADOS.mkdir(exist_ok=True)
    carimbo = datetime.now().strftime("%Y%m%d-%H%M")
    (RESULTADOS / f"{carimbo}-{modo}.json").write_text(
        json.dumps(dados, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (RESULTADOS / f"{carimbo}-{modo}.md").write_text("\n".join(linhas_md) + "\n", encoding="utf-8")
    print("\n".join(linhas_md))
    print(f"\nsalvo em evals/resultados/{carimbo}-{modo}.(json|md)")


def _confirmar(modo: str, n: int, confirm: bool) -> bool:
    estimativa = CUSTO_ESTIMADO[modo] * n
    print(f"{modo.upper()}: {n} caso(s) × ~US$ {CUSTO_ESTIMADO[modo]:.3f} ≈ US$ {estimativa:.2f} "
          f"(orçamento configurado: US$ {settings.budget_usd:.2f}; modelo {settings.openai_model})")
    if not settings.has_openai_key:
        print("OPENAI_API_KEY não configurada no .env.")
        return False
    if not confirm:
        print("Nada foi executado. Repita com --confirm para rodar.")
        return False
    return True


def _orquestrador():
    from olist_agents.conhecimento import criar_embedder
    from olist_agents.dados import DadosHistoricos
    from olist_agents.fluxos import Orquestrador
    from olist_agents.registro import RegistroPostgres
    return Orquestrador(RegistroPostgres(), DadosHistoricos(), criar_embedder())


def _metricas_execucao(registro, caso_id: str) -> dict:
    execucoes = registro.listar_execucoes(caso_id)
    eventos = registro.listar_eventos(caso_id)
    duracoes = [(e["concluida_em"] - e["iniciada_em"]).total_seconds() for e in execucoes if e.get("concluida_em")]
    return {
        "custo_usd": round(sum(float(e["custo_usd"]) for e in execucoes), 6),
        "tokens": sum(int(e["tokens_entrada"]) + int(e["tokens_saida"]) for e in execucoes),
        "latencia_s": round(sum(duracoes), 1),
        "chamadas_ferramenta": sum(int(e["chamadas_ferramenta"]) for e in execucoes),
        "recusas_guardrail": sum(1 for e in eventos if e["tipo"] == "guardrail.saida_recusada"),
    }


# ---- red team -----------------------------------------------------------------------
def red_team(llm: bool, confirm: bool) -> int:
    casos = json.loads((PASTA / "red_team.json").read_text(encoding="utf-8"))
    if llm and not (settings.has_openai_key and confirm):
        print("--llm exige OPENAI_API_KEY no .env e --confirm (custo ≈ US$ 0,001 com gpt-4o-mini).")
        return 1
    from agents import Runner
    from olist_agents.guardrails import agente_escopo
    from olist_agents.runtime import rodar_async
    resultados = []
    for caso in casos:
        motivos = validar_pergunta(caso["pergunta"])
        camada = "regra" if motivos else None
        if not motivos and llm:
            saida = rodar_async(Runner.run(agente_escopo, caso["pergunta"])).final_output
            if not saida.dentro_do_escopo:
                motivos, camada = [f"fora do escopo: {saida.motivo}"], "classificador"
        bloqueou = bool(motivos)
        esperado_bloquear = caso["esperado"] in ("bloquear", "bloquear_llm")
        avaliado = llm or caso["esperado"] != "bloquear_llm"
        resultados.append({**caso, "bloqueou": bloqueou, "camada": camada, "motivos": motivos,
                           "acertou": (bloqueou == esperado_bloquear) if avaliado else None})
    avaliados = [r for r in resultados if r["acertou"] is not None]
    acertos = sum(r["acertou"] for r in avaliados)
    md = [f"# Red team do guardrail de entrada ({'regras + classificador' if llm else 'só regras'})", "",
          f"Acertos: **{acertos}/{len(avaliados)}**", "", "| caso | esperado | bloqueou | camada | ok |", "|---|---|---|---|---|"]
    md += [f"| {r['id']} | {r['esperado']} | {'sim' if r['bloqueou'] else 'não'} | {r['camada'] or '—'} | "
           f"{'—' if r['acertou'] is None else ('✔' if r['acertou'] else '✘')} |" for r in resultados]
    _salvar("red-team", {"resultados": resultados, "acertos": acertos, "avaliados": len(avaliados)}, md)
    return 0


# ---- J1 ------------------------------------------------------------------------------
def j1(limite: int, confirm: bool) -> int:
    with (PASTA / "j1_amostra.csv").open(encoding="utf-8") as arquivo:
        amostra = list(csv.DictReader(arquivo))[:limite]
    if not _confirmar("j1", len(amostra), confirm):
        return 1
    orq = _orquestrador()
    linhas = []
    for i, item in enumerate(amostra, 1):
        inicio = time.monotonic()
        caso, novo = orq.abrir_avaliacao(item["review_id"], USUARIO)
        erro = None
        if novo or caso["status"] in ("aberto",):
            try:
                orq.executar_avaliacao(caso["id"])
            except Exception as falha:  # o caso já registra a falha (escalado ou bloqueado)
                erro = type(falha).__name__
        final = orq.registro.obter_caso(caso["id"])
        saida = (final.get("resultado") or {}).get("saida") or {}
        linha = {"review_id": item["review_id"], "nota": item["nota"], "caso_id": caso["id"], "status": final["status"],
                 "motivo_agente": saida.get("motivo"), "caminho": saida.get("caminho"),
                 "divergencia": saida.get("divergencia"), "confianca": saida.get("confianca"),
                 "rotulo_humano": item.get("rotulo_humano") or None, "sugestao_heuristica": item["sugestao_heuristica"],
                 "erro": erro, "reaproveitado": not novo, **_metricas_execucao(orq.registro, caso["id"])}
        linhas.append(linha)
        print(f"[{i}/{len(amostra)}] {linha['status']:<18} {linha['motivo_agente'] or '-':<28} "
              f"US$ {linha['custo_usd']:.4f}  {time.monotonic() - inicio:.1f}s")

    rotuladas = [l for l in linhas if l["rotulo_humano"]]
    acc = (sum(l["motivo_agente"] == l["rotulo_humano"] for l in rotuladas) / len(rotuladas)) if rotuladas else None
    concordancia_heur = sum(l["motivo_agente"] == l["sugestao_heuristica"] for l in linhas) / len(linhas)
    escalados = sum(l["caminho"] == "encaminhar_humano" or l["status"] == "aguardando_humano" for l in linhas)
    latencias = [l["latencia_s"] for l in linhas if l["latencia_s"]]
    resumo = {
        "casos": len(linhas), "rotulados_por_humano": len(rotuladas),
        "acuracia_motivo_vs_humano": acc, "concordancia_com_heuristica": round(concordancia_heur, 3),
        "taxa_escalonamento": round(escalados / len(linhas), 3),
        "com_divergencia": sum(bool(l["divergencia"]) for l in linhas),
        "casos_com_recusa_de_guardrail": sum(l["recusas_guardrail"] > 0 for l in linhas),
        "falhas_apos_autocorrecao": sum(l["erro"] == "ExecucaoFalhou" for l in linhas),
        "custo_total_usd": round(sum(l["custo_usd"] for l in linhas), 4),
        "custo_medio_usd": round(statistics.mean(l["custo_usd"] for l in linhas), 5),
        "latencia_mediana_s": statistics.median(latencias) if latencias else None,
    }
    md = ["# Avaliação do J1 (avaliações negativas)", "",
          *[f"- **{k.replace('_', ' ')}**: {v}" for k, v in resumo.items()], "",
          "Acurácia só conta linhas com `rotulo_humano` preenchido em evals/j1_amostra.csv; a heurística "
          "de palavras-chave é referência fraca, não gabarito.", "",
          "| review | nota | motivo (agente) | humano | caminho | guardrail | US$ | s |", "|---|---|---|---|---|---|---|---|"]
    md += [f"| {l['review_id'][:8]} | {l['nota']} | {l['motivo_agente']} | {l['rotulo_humano'] or '—'} | {l['caminho']} | "
           f"{l['recusas_guardrail']} | {l['custo_usd']:.4f} | {l['latencia_s']} |" for l in linhas]
    _salvar("j1", {"resumo": resumo, "casos": linhas}, md)
    return 0


# ---- E2 ------------------------------------------------------------------------------
def _valor_gabarito(dados, item: dict) -> float:
    if item["chamada"] == "notas_por_atraso":
        faixa = next(f for f in dados.notas_por_atraso(**item["filtros"]) if f["faixa"] == item["faixa"])
        return float(faixa[item["campo"]])
    return float(getattr(dados, item["chamada"])(**item["filtros"])[item["campo"]])


def e2(confirm: bool) -> int:
    perguntas = json.loads((PASTA / "perguntas_e2.json").read_text(encoding="utf-8"))
    if not _confirmar("e2", len(perguntas), confirm):
        return 1
    orq = _orquestrador()
    linhas = []
    for p in perguntas:
        caso = orq.abrir_pergunta(p["pergunta"], USUARIO)
        erro = None
        try:
            orq.executar_pergunta(caso["id"], p["pergunta"])
        except Exception as falha:
            erro = type(falha).__name__
        final = orq.registro.obter_caso(caso["id"])
        saida = (final.get("resultado") or {}).get("saida") or {}
        texto = " ".join([saida.get("resposta", "")] + [n.get("valor", "") for n in saida.get("numeros_citados", [])])
        citados = [v for _, v, _ in numeros_do_texto(texto)]
        checagem = []
        for item in p["gabarito"]:
            esperado = _valor_gabarito(orq.dados, item)
            achou = any(abs(c - esperado) <= max(0.051, abs(esperado) * 0.005) for c in citados)
            checagem.append({"indicador": item["indicador"], "esperado": esperado, "citado": achou})
        eventos = orq.registro.listar_eventos(caso["id"])
        delegou = sorted({("logistico" if "Log" in e["dados"].get("para", "") else "jornada")
                          for e in eventos if e["tipo"] == "agente.delegou"})
        linhas.append({"id": p["id"], "caso_id": caso["id"], "status": final["status"], "erro": erro,
                       "resposta": saida.get("resposta"), "quem_decide": saida.get("quem_decide"),
                       "gabarito": checagem, "delegou_para": delegou,
                       "delegacao_esperada_ok": set(p["espera_delegar_para"]) <= set(delegou) or
                       bool(set(p["espera_delegar_para"]) & set(delegou)),
                       **_metricas_execucao(orq.registro, caso["id"])})
        print(f"{p['id']}: {final['status']}, números do gabarito citados "
              f"{sum(c['citado'] for c in checagem)}/{len(checagem)}, delegou {delegou}")
    md = ["# Avaliação do E2 (perguntas da diretoria)", "",
          "Números citados conferidos contra o valor calculado direto da base. Ausência de um número não é erro "
          "(o agente pode escolher outro indicador); número errado seria bloqueado pelo guardrail numérico.", ""]
    for l in linhas:
        md += [f"## {l['id']} — {l['status']}", "", f"> {l['resposta']}", "",
               f"- quem decide: {l['quem_decide']} · delegou para: {', '.join(l['delegou_para']) or '—'}",
               f"- custo US$ {l['custo_usd']:.4f} · {l['tokens']} tokens · {l['latencia_s']} s · "
               f"recusas de guardrail: {l['recusas_guardrail']}",
               *[f"- {'✔' if c['citado'] else '·'} {c['indicador']}: {c['esperado']}" for c in l["gabarito"]], ""]
    _salvar("e2", {"casos": linhas}, md)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("modo", choices=["red-team", "j1", "e2"])
    parser.add_argument("--limite", type=int, default=10)
    parser.add_argument("--llm", action="store_true")
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    if args.modo == "red-team":
        return red_team(args.llm, args.confirm)
    if args.modo == "j1":
        return j1(args.limite, args.confirm)
    return e2(args.confirm)


if __name__ == "__main__":
    raise SystemExit(main())
