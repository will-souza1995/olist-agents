"""Score de risco do pedido — REGRA, não agente (relatório Fase 2, Evidência 7 — Logística).

Cada critério presente soma 1 ponto, usando só o que se sabe na criação do pedido:
  1. rota fora do estado do seller;
  2. seller que perdeu o prazo de postagem em 15% ou mais dos pedidos anteriores;
  3. estado de destino com taxa de atraso acima de 10%;
  4. categoria com taxa de atraso acima de 9%.
0 ponto = baixo · 1 = médio · 2 ou mais = alto. Limitação conhecida (relatório): os cortes
de estado e categoria foram calculados com a própria base e precisam de validação fora dela.
"""
from __future__ import annotations

from typing import Any


def calcular_score(pedido: dict[str, Any], historico_seller: dict[str, Any],
                   taxas: dict[str, dict[str, float]]) -> dict[str, Any]:
    criterios = []
    uf_sellers = pedido.get("uf_sellers") or []
    if any(uf != pedido.get("uf_cliente") for uf in uf_sellers):
        criterios.append("rota fora do estado do seller")
    if (historico_seller.get("pct_postagem_fora_prazo") or 0) >= 15:
        criterios.append(f"seller perdeu o prazo de postagem em {historico_seller['pct_postagem_fora_prazo']}% "
                         "dos pedidos anteriores (corte: 15%)")
    taxa_uf = taxas["uf"].get(pedido.get("uf_cliente"), 0.0)
    if taxa_uf > 0.10:
        criterios.append(f"destino {pedido.get('uf_cliente')} com taxa de atraso de {taxa_uf * 100:.1f}% (corte: 10%)")
    piores = [(c, taxas["categoria"].get(c, 0.0)) for c in pedido.get("categorias") or []]
    categoria, taxa_cat = max(piores, key=lambda x: x[1], default=(None, 0.0))
    if taxa_cat > 0.09:
        criterios.append(f"categoria {categoria} com taxa de atraso de {taxa_cat * 100:.1f}% (corte: 9%)")
    pontos = len(criterios)
    nivel = "baixo" if pontos == 0 else "medio" if pontos == 1 else "alto"
    return {"nivel": nivel, "pontos": pontos, "criterios": criterios, "metodo": "regra (Evidência 7 — Logística)"}
