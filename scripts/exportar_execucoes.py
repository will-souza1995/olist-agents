"""Exporta casos do registro para docs/execucoes/ (amostras de execução versionáveis no Git).

    python scripts/exportar_execucoes.py                 # últimos 10 casos concluídos ou escalados
    python scripts/exportar_execucoes.py --caso <id>     # um caso específico

Cada arquivo mostra a linha do tempo completa (regras, intenção declarada, ferramentas,
guardrails, custo e decisão humana). Não há dado pessoal: os comentários já são redigidos
pelas ferramentas e os ids de cliente não aparecem nos eventos.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from olist_agents.pii import redigir  # noqa: E402
from olist_agents.registro import RegistroPostgres  # noqa: E402

DESTINO = RAIZ / "docs" / "execucoes"


def _json(valor, limite=1800) -> str:
    texto = json.dumps(valor, ensure_ascii=False, indent=2, default=str)
    return texto if len(texto) <= limite else texto[:limite] + "\n… (truncado)"


def _linha(e: dict) -> list[str]:
    d = e["dados"]
    cab = f"**{e['seq']:02d} · {e['ator']} · `{e['tipo']}`**"
    if e["tipo"] == "ferramenta.chamada":
        return [cab, f"- Pensar (intenção declarada): {d.get('intencao')}",
                f"- Agir: `{d.get('ferramenta')}({json.dumps(d.get('argumentos'), ensure_ascii=False)})`", ""]
    if e["tipo"] == "ferramenta.resultado":
        return [cab, f"- Observar ({d.get('duracao_ms')} ms):", "```json", _json(d.get("resultado")), "```", ""]
    return [cab, "```json", _json(d), "```", ""]


def exportar(registro: RegistroPostgres, caso: dict) -> Path:
    eventos = registro.listar_eventos(caso["id"])
    execucoes = registro.listar_execucoes(caso["id"])
    contatos = registro.contatos(caso_id=caso["id"])
    custo = sum(float(x["custo_usd"]) for x in execucoes)
    tokens = sum(int(x["tokens_entrada"]) + int(x["tokens_saida"]) for x in execucoes)
    md = [f"# {caso['titulo']}", "",
          f"- caso `{caso['id']}` · tipo **{caso['tipo']}** · status **{caso['status']}** · risco {caso['risco'] or '—'}",
          f"- {len(execucoes)} execução(ões) de agente · {tokens} tokens · US$ {custo:.5f} (estimado)",
          "- Dados históricos Olist 2016–2018; mensagens registradas são simuladas (nada é enviado).", "",
          "## Resultado", "", "```json", _json(caso.get("resultado"), 4000), "```", ""]
    if contatos:
        md += ["## Mensagens registradas", ""] + [f"- para o {c['parte']}: {redigir(c['mensagem']).texto}" for c in contatos] + [""]
    md += ["## Linha do tempo", ""]
    for e in eventos:
        md += _linha(e)
    DESTINO.mkdir(parents=True, exist_ok=True)
    caminho = DESTINO / f"{caso['tipo']}-{caso['id'][:8]}.md"
    caminho.write_text("\n".join(md), encoding="utf-8")
    return caminho


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--caso")
    parser.add_argument("--limite", type=int, default=10)
    args = parser.parse_args()
    registro = RegistroPostgres()
    if args.caso:
        casos = [registro.obter_caso(args.caso)]
        if not casos[0]:
            print("caso não encontrado")
            return 1
    else:
        casos = [c for c in registro.listar_casos(limite=200)
                 if c["status"] in ("concluido", "aguardando_humano", "bloqueado")][: args.limite]
    for caso in casos:
        print(exportar(registro, caso).relative_to(RAIZ))
    if not casos:
        print("nenhum caso para exportar ainda")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
