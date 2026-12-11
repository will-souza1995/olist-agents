"""Gera docs/02-agentes.md a partir do catálogo em código (a ficha nunca diverge do que roda).

    python scripts/gerar_fichas.py
"""
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from olist_agents.agentes import catalogo  # noqa: E402


def main() -> int:
    md = ["# Fichas dos agentes", "",
          "> Gerado por `scripts/gerar_fichas.py` a partir de `olist_agents/agentes/`. Não edite à mão.", "",
          "Cada agente tem uma persona e vários **modos** (casos de uso do relatório da Fase 2). Cada modo define "
          "o prompt (arquivo versionado), as ferramentas que o agente **pode** chamar (nenhuma outra existe para ele), "
          "o formato de saída estruturado (validado por Pydantic) e os guardrails que conferem a saída.", ""]
    for agente in catalogo():
        md += [f"## {agente['nome']}", "", f"**Objetivo:** {agente['objetivo']}", "",
               "<details><summary>Persona</summary>", "", agente["persona"].strip(), "", "</details>", ""]
        for modo in agente["modos"]:
            md += [f"### {modo['codigo']} — {modo['titulo']}", "",
                   f"- **Prompt:** `{modo['arquivo_prompt']}`",
                   f"- **Ferramentas:** {', '.join(f'`{t}`' for t in modo['ferramentas'])}",
                   f"- **Saída:** {', '.join(modo['formato_saida'])}",
                   f"- **Guardrails:** {' · '.join(modo['guardrails'])}", ""]
    destino = RAIZ / "docs" / "02-agentes.md"
    destino.parent.mkdir(exist_ok=True)
    destino.write_text("\n".join(md), encoding="utf-8")
    print(destino.relative_to(RAIZ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
