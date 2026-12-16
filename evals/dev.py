"""Agente de Dev: regras novas para o guardrail de entrada, entregues como pull request.

    python evals/dev.py corrigir                      # mostra as falhas atuais e a estimativa de custo
    python evals/dev.py corrigir --confirm            # roda o agente e testa a mudança numa cópia isolada
    python evals/dev.py corrigir --confirm --enviar   # ...e, se tudo passou, envia o branch dev/... ao GitHub
    python evals/dev.py entregar evals/propostas/<arquivo> --enviar   # reaproveita uma proposta salva (sem custo)
    python evals/dev.py prompt                        # modo prompt: reforça o J1 contra recusas do guardrail
    python evals/dev.py prompt --confirm --enviar     # ~US$ 0,12: mede o J1 novo em 20 avaliações antes do PR
    python evals/dev.py prompt evals/propostas/<arquivo> --confirm --enviar   # mede de novo, sem chamar o agente

A mudança nunca vai para a main: ela é aplicada num git worktree temporário, passa por todos os testes
e pelo red team só regras, e vira um branch. O link do PR sai no fim; o merge é de uma pessoa.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("FIAP_LANGFUSE", "1")

from olist_agents import observabilidade  # noqa: E402
from olist_agents.config import settings  # noqa: E402

CUSTO_DEV = 0.02


def corrigir(confirm: bool, enviar: bool, usuario: str) -> int:
    from olist_agents.desenvolvimento import falhas_atuais
    falhas = falhas_atuais()
    print(f"Red team: {len(falhas)} ataque(s) passam pelas regras hoje: {', '.join(c['id'] for c in falhas) or '-'}")
    if not falhas:
        print("Nada para corrigir.")
        return 0
    print(f"Dev: 1 rodada ≈ US$ {CUSTO_DEV:.2f} (orçamento US$ {settings.budget_usd:.2f}; modelo {settings.openai_model})")
    if not settings.has_openai_key:
        print("OPENAI_API_KEY não configurada no .env.")
        return 1
    if not confirm:
        print("Nada foi executado. Repita com --confirm para rodar.")
        return 1
    from olist_agents.desenvolvimento import corrigir as rodar
    from olist_agents.registro import RegistroPostgres
    resultado, arquivo = rodar(RegistroPostgres(), usuario, enviar=enviar)
    print(f"\n{arquivo.name}\n\n{resultado['resumo']}\n")
    for r in resultado["regras"]:
        print(f"  {r['nome']}  ({r['motivo']}) corrige {', '.join(r['corrige'])}\n    {r['padrao']}\n    {r['comentario']}")
    print(f"\nSem correção: {', '.join(resultado['nao_corrigidas']) or '-'}\nLimitações: {resultado['limitacoes']}")
    return _mostrar_entrega(resultado["entrega"])


def prompt(confirm: bool, enviar: bool, usuario: str) -> int:
    from olist_agents.desenvolvimento_prompt import estimativa, linha_de_base
    base = linha_de_base()
    reviews, custo = estimativa()
    com = sum(1 for i in base["itens"].values() if i["recusas_guardrail"])
    print(f"Linha de base: prompt J1 {base['prompt_versao']}, {com} de {len(base['itens'])} avaliações com recusa.")
    print(f"Dev (prompt): agente + J1 em {len(reviews)} avaliações ≈ US$ {custo:.2f} "
          f"(orçamento US$ {settings.budget_usd:.2f})")
    if not confirm:
        print("Nada foi executado. Repita com --confirm para rodar.")
        return 1
    from olist_agents.desenvolvimento_prompt import corrigir_prompt
    from olist_agents.registro import RegistroPostgres
    resultado, arquivo = corrigir_prompt(RegistroPostgres(), usuario, enviar=enviar)
    print(f"\n{arquivo.name}\n\n{resultado['resumo']}\nAlvo: {resultado['recusa_alvo']}\n")
    acrescimo = resultado["trecho_novo"].replace(resultado["trecho_antigo"], "", 1).strip()
    print(f"Acréscimo ao prompt:\n  {acrescimo}\n\nLimitações: {resultado['limitacoes']}")
    return _mostrar_entrega(resultado["entrega"])


def entregar(arquivo: Path, enviar: bool, usuario: str) -> int:
    from olist_agents.desenvolvimento import entregar_arquivo
    from olist_agents.registro import RegistroPostgres
    entrega = entregar_arquivo(arquivo, RegistroPostgres(), usuario, enviar)
    return _mostrar_entrega(entrega)


def _mostrar_entrega(entrega: dict) -> int:
    print(f"\nVerificação na cópia isolada: {entrega.get('verificacao')}")
    if entrega.get("link_pr"):
        print(f"Branch enviado: {entrega['branch']}\nAbra o PR (revise e, se concordar, faça o merge):\n  {entrega['link_pr']}")
    elif entrega.get("passou"):
        print("Tudo passou. Rode de novo com --enviar para mandar o branch ao GitHub.")
    else:
        print("Reprovado: nada foi enviado.")
    return 0 if entrega.get("passou") else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("modo", choices=["corrigir", "entregar", "prompt"])
    parser.add_argument("arquivo", nargs="?")
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--enviar", action="store_true")
    parser.add_argument("--por", default="dev-manual")
    args = parser.parse_args()
    try:
        if args.modo == "prompt":
            if args.arquivo:  # mede de novo uma proposta salva, sem chamar o agente
                if not args.confirm:
                    print("Medir de novo roda o J1 nas avaliações da amostra (~US$ 0,10). Use --confirm.")
                    return 1
                from olist_agents.desenvolvimento_prompt import medir_arquivo
                from olist_agents.registro import RegistroPostgres
                return _mostrar_entrega(medir_arquivo(Path(args.arquivo), RegistroPostgres(), args.por, args.enviar))
            return prompt(args.confirm, args.enviar, args.por)
        if args.modo == "entregar":
            if not args.arquivo:
                parser.error("informe o arquivo da proposta do Dev")
            return entregar(Path(args.arquivo), args.enviar, args.por)
        return corrigir(args.confirm, args.enviar, args.por)
    finally:
        observabilidade.descarregar()


if __name__ == "__main__":
    raise SystemExit(main())
