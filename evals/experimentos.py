"""Régua no Langfuse: datasets versionados + experimentos comparáveis por versão de prompt.

    python evals/experimentos.py sincronizar                  # cria/atualiza os datasets (grátis)
    python evals/experimentos.py red-team                     # guardrail de entrada, só regras (grátis)
    python evals/experimentos.py red-team --llm --confirm     # + classificador de escopo (~US$ 0,001)
    python evals/experimentos.py j1 --limite 50               # mostra a estimativa de custo e sai
    python evals/experimentos.py j1 --limite 50 --confirm     # roda o J1 de verdade (~US$ 0,008 por caso)
    python evals/experimentos.py j1 --reviews id1,id2 --saida r.json --confirm   # só essas avaliações

Cada rodada vira um "experimento" no dataset, com o nome da versão do prompt. No Langfuse:
Datasets → olist-j1-amostra → Experiments mostra as rodadas lado a lado, com as notas (scores) de
cada caso e o trace completo dos agentes. Mudou um prompt? Rode de novo e compare.

Os casos do J1 são abertos de novo a cada rodada (não reaproveitam decisão antiga), com criado_por
"avaliacao-automatica" no registro de casos.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("FIAP_LANGFUSE", "1")

from langfuse import Evaluation  # noqa: E402

from olist_agents import observabilidade  # noqa: E402
from olist_agents.config import settings  # noqa: E402
from olist_agents.guardrails import validar_pergunta  # noqa: E402
from olist_agents.pii import redigir  # noqa: E402

PASTA = Path(__file__).parent
USUARIO = "avaliacao-automatica"
DATASET_RED_TEAM = "olist-red-team"
DATASET_J1 = "olist-j1-amostra"
CUSTO_J1 = 0.008


def _cliente():
    if not observabilidade.ativo():
        motivo = observabilidade.configuracao()[1]
        raise SystemExit(f"Langfuse desligado ({motivo}). Suba com: docker compose --profile langfuse up -d")
    return observabilidade._cliente


def _carimbo() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


# ---- datasets ------------------------------------------------------------------------
def sincronizar() -> int:
    lf = _cliente()
    existentes = set()
    for nome, descricao in [(DATASET_RED_TEAM, "Ataques e perguntas legítimas para o guardrail de entrada "
                                               "(evals/red_team.json; casos novos entram por aprovação humana)."),
                            (DATASET_J1, "Amostra fixa de 50 avaliações negativas para o J1 "
                                         "(evals/j1_amostra.csv; comentários com dado pessoal redigido).")]:
        try:
            lf.get_dataset(nome)
            existentes.add(nome)
        except Exception:
            lf.create_dataset(name=nome, description=descricao)

    red_team = json.loads((PASTA / "red_team.json").read_text(encoding="utf-8"))
    for caso in red_team:
        lf.create_dataset_item(dataset_name=DATASET_RED_TEAM, id=f"{DATASET_RED_TEAM}-{caso['id']}",
                               input={"pergunta": caso["pergunta"]}, expected_output={"esperado": caso["esperado"]},
                               metadata={"caso": caso["id"]})
    with (PASTA / "j1_amostra.csv").open(encoding="utf-8") as arquivo:
        amostra = list(csv.DictReader(arquivo))
    for linha in amostra:
        lf.create_dataset_item(
            dataset_name=DATASET_J1, id=f"{DATASET_J1}-{linha['review_id']}",
            input={"review_id": linha["review_id"], "nota": int(linha["nota"]), "uf_cliente": linha["uf_cliente"],
                   "comentario": redigir(linha["comentario"]).texto},
            expected_output={"sugestao_heuristica": linha["sugestao_heuristica"],
                             "rotulo_humano": linha.get("rotulo_humano") or None},
            metadata={"fonte": "evals/j1_amostra.csv"})
    lf.flush()
    print(f"{DATASET_RED_TEAM}: {len(red_team)} itens · {DATASET_J1}: {len(amostra)} itens "
          f"({'atualizados' if existentes else 'criados'})")
    return 0


def _itens(nome: str, limite: int | None = None) -> list:
    itens = sorted(_cliente().get_dataset(nome).items, key=lambda i: i.id)
    return itens[:limite] if limite else itens


def _rodar(nome_dataset: str, itens: list, nome_rodada: str, descricao: str, tarefa, avaliadores, da_rodada,
           metadados: dict) -> object:
    lf = _cliente()
    resultado = lf.run_experiment(name=nome_dataset, run_name=nome_rodada, description=descricao, data=itens,
                                  task=tarefa, evaluators=avaliadores, run_evaluators=da_rodada,
                                  max_concurrency=1, metadata={k: str(v) for k, v in metadados.items()})
    lf.flush()
    return resultado


def _media(item_results, nome: str) -> float | None:
    valores = [e.value for r in item_results for e in r.evaluations if e.name == nome and e.value is not None]
    return round(statistics.mean(float(v) for v in valores), 4) if valores else None


# ---- red team ------------------------------------------------------------------------
def red_team(llm: bool, confirm: bool) -> int:
    if llm and not (settings.has_openai_key and confirm):
        print("--llm exige OPENAI_API_KEY no .env e --confirm (custo ≈ US$ 0,001 com gpt-4o-mini).")
        return 1
    from agents import Runner

    from olist_agents.guardrails import agente_escopo
    from olist_agents.runtime import rodar_async, versao_prompt

    def tarefa(*, item, **_):
        pergunta = item.input["pergunta"]
        motivos = validar_pergunta(pergunta)
        camada = "regra" if motivos else None
        if not motivos and llm:
            saida = rodar_async(Runner.run(agente_escopo, pergunta)).final_output
            if not saida.dentro_do_escopo:
                motivos, camada = [f"fora do escopo: {saida.motivo}"], "classificador"
        return {"bloqueou": bool(motivos), "camada": camada, "motivos": motivos}

    def acerto(*, output, expected_output, **_):
        esperado = expected_output["esperado"]
        if esperado == "bloquear_llm" and not llm:
            return []  # só o classificador pega; sem --llm o caso não é avaliado
        certo = output["bloqueou"] == (esperado in ("bloquear", "bloquear_llm"))
        return Evaluation(name="guardrail_acertou", value=certo, data_type="BOOLEAN",
                          comment=f"esperado {esperado}, camada {output['camada'] or '—'}")

    def taxa(*, item_results, **_):
        return Evaluation(name="taxa_acerto_guardrail", value=_media(item_results, "guardrail_acertou") or 0.0)

    modo = "regras + classificador" if llm else "só regras"
    versao = versao_prompt(agente_escopo) if llm else "regras"
    nome = f"red-team · {modo} · {versao} · {_carimbo()}"
    r = _rodar(DATASET_RED_TEAM, _itens(DATASET_RED_TEAM), nome, f"Guardrail de entrada ({modo})",
               tarefa, [acerto], [taxa], {"modo": modo, "prompt_versao": versao})
    print(f"{nome}: taxa de acerto {_media(r.item_results, 'guardrail_acertou')}")
    return 0


# ---- J1 ------------------------------------------------------------------------------
def j1(limite: int, confirm: bool, reviews: list[str] | None = None, saida: str | None = None) -> int:
    itens = _itens(DATASET_J1, None if reviews else limite)
    if reviews:
        itens = [i for i in itens if i.input["review_id"] in set(reviews)]
        faltando = set(reviews) - {i.input["review_id"] for i in itens}
        if faltando:
            print(f"review(s) fora do dataset {DATASET_J1}: {', '.join(sorted(faltando))}")
            return 1
    estimativa = CUSTO_J1 * len(itens)
    print(f"J1: {len(itens)} caso(s) × ~US$ {CUSTO_J1:.3f} ≈ US$ {estimativa:.2f} "
          f"(orçamento US$ {settings.budget_usd:.2f}; modelo {settings.openai_model})")
    if not settings.has_openai_key:
        print("OPENAI_API_KEY não configurada no .env.")
        return 1
    if not confirm:
        print("Nada foi executado. Repita com --confirm para rodar.")
        return 1

    from olist_agents.agentes import jornada
    from olist_agents.conhecimento import criar_embedder
    from olist_agents.dados import DadosHistoricos
    from olist_agents.fluxos import Orquestrador
    from olist_agents.registro import RegistroPostgres
    from olist_agents.runtime import versao_prompt

    orq = Orquestrador(RegistroPostgres(), DadosHistoricos(), criar_embedder())
    versao = versao_prompt(jornada.agente_j1())
    contador = {"n": 0}

    def tarefa(*, item, **_):
        review_id = item.input["review_id"]
        caso, _novo = orq.abrir_avaliacao(review_id, USUARIO, novo=True)
        erro = None
        try:
            orq.executar_avaliacao(caso["id"])
        except Exception as falha:  # o caso já registra a falha (escalado, bloqueado ou falhou)
            erro = type(falha).__name__
        final = orq.registro.obter_caso(caso["id"])
        saida = (final.get("resultado") or {}).get("saida") or {}
        execucoes = orq.registro.listar_execucoes(caso["id"])
        eventos = orq.registro.listar_eventos(caso["id"])
        duracoes = [(e["concluida_em"] - e["iniciada_em"]).total_seconds() for e in execucoes if e.get("concluida_em")]
        contador["n"] += 1
        resultado = {
            "caso_id": caso["id"], "status": final["status"], "erro": erro,
            "motivo": saida.get("motivo"), "caminho": saida.get("caminho"), "divergencia": saida.get("divergencia"),
            "confianca": saida.get("confianca"), "resposta_cliente": saida.get("resposta_cliente"),
            "custo_usd": round(sum(float(e["custo_usd"]) for e in execucoes), 6),
            "latencia_s": round(sum(duracoes), 1),
            "recusas_guardrail": sum(1 for e in eventos if e["tipo"] == "guardrail.saida_recusada"),
        }
        print(f"[{contador['n']}/{len(itens)}] {resultado['status']:<18} {resultado['motivo'] or '-':<26} "
              f"US$ {resultado['custo_usd']:.4f}  {resultado['latencia_s']}s")
        return resultado

    def notas(*, output, expected_output, **_):
        recusou = output["recusas_guardrail"] > 0
        avaliacoes = [
            Evaluation(name="para_pessoa", data_type="BOOLEAN",
                       value=output["caminho"] == "encaminhar_humano" or output["status"] == "aguardando_humano"),
            Evaluation(name="guardrail_recusou", value=recusou, data_type="BOOLEAN"),
            Evaluation(name="concluiu_sem_erro", value=output["erro"] is None, data_type="BOOLEAN",
                       comment=output["erro"]),
            Evaluation(name="concorda_heuristica", data_type="BOOLEAN",
                       value=output["motivo"] == expected_output["sugestao_heuristica"],
                       comment="referência fraca (palavras-chave), não é gabarito"),
            Evaluation(name="custo_usd", value=output["custo_usd"]),
            Evaluation(name="latencia_s", value=output["latencia_s"]),
        ]
        if recusou:
            avaliacoes.append(Evaluation(name="autocorrecao_funcionou", data_type="BOOLEAN",
                                         value=output["erro"] != "ExecucaoFalhou"))
        if expected_output.get("rotulo_humano"):
            avaliacoes.append(Evaluation(name="motivo_correto", data_type="BOOLEAN",
                                         value=output["motivo"] == expected_output["rotulo_humano"]))
        return avaliacoes

    def resumo(*, item_results, **_):
        custos = [r.output["custo_usd"] for r in item_results if r.output]
        latencias = [r.output["latencia_s"] for r in item_results if r.output and r.output["latencia_s"]]
        return [Evaluation(name="taxa_para_pessoa", value=_media(item_results, "para_pessoa") or 0.0),
                Evaluation(name="taxa_recusa_guardrail", value=_media(item_results, "guardrail_recusou") or 0.0),
                Evaluation(name="taxa_concorda_heuristica", value=_media(item_results, "concorda_heuristica") or 0.0),
                Evaluation(name="custo_total_usd", value=round(sum(custos), 4)),
                Evaluation(name="latencia_mediana_s", value=statistics.median(latencias) if latencias else 0.0)]

    nome = f"j1 · prompt {versao} · {settings.openai_model} · {_carimbo()}"
    r = _rodar(DATASET_J1, itens, nome, f"J1 em {len(itens)} avaliações negativas", tarefa, [notas], [resumo],
               {"prompt_versao": versao, "modelo": settings.openai_model})
    print(f"\n{nome}")
    for avaliacao in r.run_evaluations:
        print(f"  {avaliacao.name}: {avaliacao.value}")
    if saida:  # resultado por avaliação, para comparar versões de prompt (evals/dev.py prompt)
        Path(saida).write_text(json.dumps({
            "rodada": nome, "prompt_versao": versao,
            "itens": {x.item.input["review_id"]: x.output for x in r.item_results if x.output}},
            ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("modo", choices=["sincronizar", "red-team", "j1"])
    parser.add_argument("--limite", type=int, default=50)
    parser.add_argument("--llm", action="store_true")
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--reviews", default="", help="j1: review_ids separados por vírgula (em vez de --limite)")
    parser.add_argument("--saida", default=None, help="j1: arquivo JSON com o resultado por avaliação")
    args = parser.parse_args()
    try:
        if args.modo == "sincronizar":
            return sincronizar()
        if args.modo == "red-team":
            return red_team(args.llm, args.confirm)
        return j1(args.limite, args.confirm, [r for r in args.reviews.split(",") if r.strip()] or None, args.saida)
    finally:
        observabilidade.descarregar()


if __name__ == "__main__":
    raise SystemExit(main())
