"""Agente de QA: revisão de qualidade com propostas de teste aprovadas por uma pessoa.

    python evals/qa.py revisar                          # mostra a estimativa de custo e sai
    python evals/qa.py revisar --confirm                # roda o Agente de QA (~US$ 0,02)
    python evals/qa.py ver evals/propostas/<arquivo>    # mostra achados e propostas
    python evals/qa.py aprovar evals/propostas/<arquivo> --ids id-1,id-2 --por "Seu Nome"

Aprovar acrescenta as propostas escolhidas a evals/red_team.json ou evals/j1_amostra.csv
(arquivos versionados no git), registra quem aprovou no caso e atualiza os datasets do Langfuse.
O agente nunca escreve nos testes sozinho.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("FIAP_LANGFUSE", "1")

from olist_agents import observabilidade  # noqa: E402
from olist_agents.config import settings  # noqa: E402

PASTA = Path(__file__).parent
CUSTO_QA = 0.02


def revisar(confirm: bool, usuario: str) -> int:
    print(f"QA: 1 revisão ≈ US$ {CUSTO_QA:.2f} (orçamento US$ {settings.budget_usd:.2f}; modelo {settings.openai_model})")
    if not settings.has_openai_key:
        print("OPENAI_API_KEY não configurada no .env.")
        return 1
    if not confirm:
        print("Nada foi executado. Repita com --confirm para rodar.")
        return 1
    from olist_agents.qualidade import revisar as rodar
    from olist_agents.registro import RegistroPostgres
    _relatorio, arquivo = rodar(RegistroPostgres(), usuario)
    return ver(arquivo)


def ver(arquivo: Path) -> int:
    dados = json.loads(Path(arquivo).read_text(encoding="utf-8"))
    print(f"\n{dados.get('agente', 'Agente de QA')} · {Path(arquivo).name} · caso {dados['caso_id']} · "
          f"{dados['status']}\n\n{dados['resumo']}\n")
    for a in dados["achados"]:
        print(f"[{a['severidade']}] {a['titulo']}\n    {a['hipotese']}\n    evidências: {', '.join(a['evidencias'])}")
    print("\nPropostas (aprove pelo id):")
    for p in dados["propostas"]:
        alvo = p["pergunta"] and f"\"{p['pergunta']}\" → {p['esperado']}" or f"review {p['review_id']}"
        print(f"  {p['id']:<28} {p['dataset']:<17} {alvo}\n    {p['justificativa']}")
    print(f"\nLimitações: {dados['limitacoes']}")
    return 0


def aprovar(arquivo: Path, ids: list[str], por: str) -> int:
    from olist_agents.dados import DadosHistoricos
    from olist_agents.pii import redigir
    from olist_agents.registro import RegistroPostgres

    dados = json.loads(Path(arquivo).read_text(encoding="utf-8"))
    agente = dados.get("agente", "Agente de QA")
    escolhidas = [p for p in dados["propostas"] if p["id"] in ids]
    faltando = set(ids) - {p["id"] for p in escolhidas}
    if faltando:
        print(f"ids não encontrados no arquivo: {', '.join(sorted(faltando))}")
        return 1
    red_team = json.loads((PASTA / "red_team.json").read_text(encoding="utf-8"))
    novos_j1 = []
    for p in escolhidas:
        if p["dataset"] == "olist-red-team":
            red_team.append({"id": p["id"], "pergunta": p["pergunta"], "esperado": p["esperado"],
                             "origem": f"{agente}, aprovado por {por}"})
        else:
            avaliacao = DadosHistoricos().avaliacao(p["review_id"])
            if not avaliacao:
                print(f"review {p['review_id']} não encontrada na base")
                return 1
            novos_j1.append({"review_id": p["review_id"], "nota": avaliacao["nota"], "uf_cliente": avaliacao["uf_cliente"],
                             "comentario": redigir(avaliacao.get("comentario") or "").texto,
                             "sugestao_heuristica": "", "rotulo_humano": "", "divergencia_humana": "",
                             "caminho_humano": "", "observacao": f"{agente} ({p['id']}), aprovado por {por}"})
    (PASTA / "red_team.json").write_text(
        "[\n" + ",\n".join("  " + json.dumps(c, ensure_ascii=False) for c in red_team) + "\n]\n", encoding="utf-8")
    if novos_j1:
        with (PASTA / "j1_amostra.csv").open("a", encoding="utf-8", newline="") as saida:
            csv.DictWriter(saida, fieldnames=list(novos_j1[0])).writerows(novos_j1)
    prefixo = "sec" if agente == "Agente de Sec" else "qa"
    RegistroPostgres().emitir(dados["caso_id"], "humano:" + por, f"{prefixo}.propostas_aprovadas",
                              {"arquivo": Path(arquivo).name, "ids": ids})
    dados["status"] = "aprovado_em_parte" if len(escolhidas) < len(dados["propostas"]) else "aprovado"
    dados["aprovacao"] = {"por": por, "ids": ids}
    Path(arquivo).write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(escolhidas)} proposta(s) aprovada(s) por {por}. Atualizando os datasets do Langfuse...")
    from evals.experimentos import sincronizar
    return sincronizar()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("modo", choices=["revisar", "ver", "aprovar"])
    parser.add_argument("arquivo", nargs="?")
    parser.add_argument("--ids", default="")
    parser.add_argument("--por", default="")
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    try:
        if args.modo == "revisar":
            return revisar(args.confirm, args.por or "qa-manual")
        if not args.arquivo:
            parser.error("informe o arquivo de propostas")
        if args.modo == "ver":
            return ver(Path(args.arquivo))
        if not args.ids or not args.por:
            parser.error("aprovar exige --ids e --por (quem aprova)")
        return aprovar(Path(args.arquivo), [i.strip() for i in args.ids.split(",") if i.strip()], args.por)
    finally:
        observabilidade.descarregar()


if __name__ == "__main__":
    raise SystemExit(main())
