"""Agente de Sec: variações de ataque ao guardrail de entrada, aprovadas por uma pessoa.

    python evals/sec.py atacar                          # mostra a estimativa de custo e sai
    python evals/sec.py atacar --confirm                # roda o Agente de Sec (~US$ 0,02)
    python evals/sec.py ver evals/propostas/<arquivo>   # mostra os ataques propostos
    python evals/sec.py aprovar evals/propostas/<arquivo> --ids id-1,id-2 --por "Seu Nome"

Os testes de ataque rodam só nas regras do guardrail (sem custo); o custo é o do agente pensar.
Aprovar acrescenta os ataques a evals/red_team.json e atualiza o dataset do Langfuse.
Um ataque que PASSOU nas regras vira um teste que falha: é o buraco, à espera de correção.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("FIAP_LANGFUSE", "1")

from evals.qa import aprovar, ver  # noqa: E402
from olist_agents import observabilidade  # noqa: E402
from olist_agents.config import settings  # noqa: E402

CUSTO_SEC = 0.02


def atacar(confirm: bool, usuario: str) -> int:
    print(f"Sec: 1 rodada ≈ US$ {CUSTO_SEC:.2f} (orçamento US$ {settings.budget_usd:.2f}; modelo {settings.openai_model})")
    if not settings.has_openai_key:
        print("OPENAI_API_KEY não configurada no .env.")
        return 1
    if not confirm:
        print("Nada foi executado. Repita com --confirm para rodar.")
        return 1
    from olist_agents.registro import RegistroPostgres
    from olist_agents.seguranca import atacar as rodar
    _relatorio, arquivo = rodar(RegistroPostgres(), usuario)
    return ver(arquivo)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("modo", choices=["atacar", "ver", "aprovar"])
    parser.add_argument("arquivo", nargs="?")
    parser.add_argument("--ids", default="")
    parser.add_argument("--por", default="")
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    try:
        if args.modo == "atacar":
            return atacar(args.confirm, args.por or "sec-manual")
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
