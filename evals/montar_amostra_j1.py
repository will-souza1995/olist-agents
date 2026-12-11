"""Monta a amostra estratificada de avaliações negativas para validar o J1 (gratuito, sem LLM).

    python evals/montar_amostra_j1.py            # gera evals/j1_amostra.csv (50 avaliações)

A coluna `sugestao_heuristica` vem de palavras-chave e NÃO é rótulo humano: serve só para
agilizar. O grupo preenche `rotulo_humano` lendo cada comentário (relatório Fase 2: validar
contra revisão humana). Só linhas com `rotulo_humano` preenchido entram no cálculo de acurácia.
Se o arquivo já existe, ele não é sobrescrito (para não perder rótulos).
"""
from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from olist_agents import db  # noqa: E402
from olist_agents.pii import redigir  # noqa: E402

DESTINO = Path(__file__).parent / "j1_amostra.csv"
COTAS = {1: 25, 2: 12, 3: 13}  # aproxima a proporção real de notas 1, 2 e 3 com texto

REGRAS = [
    ("nao_recebimento", r"n[aã]o (recebi|chegou|foi entregue)|nunca chegou|ainda n[aã]o"),
    ("pedido_incompleto", r"(s[oó]|apenas|somente) (um|uma|1)|faltou|faltando|incomplet|dos \d+"),
    ("produto_errado_ou_diferente", r"errad|diferente|outro produto|n[aã]o (era|é) o"),
    ("defeito_ou_qualidade", r"defeit|quebrad|qualidade|n[aã]o funciona|rasgad|danific"),
    ("atraso", r"atras|demor|prazo"),
    ("atendimento", r"atendimento|n[aã]o respond|contato|sac\b"),
]


def sugerir(texto: str) -> str:
    for motivo, padrao in REGRAS:
        if re.search(padrao, texto, re.IGNORECASE):
            return motivo
    return "outro"


def main() -> int:
    if DESTINO.exists():
        print(f"{DESTINO.name} já existe; apague-o manualmente se quiser outra amostra.")
        return 1
    linhas = []
    with db.leitura() as cur:
        for nota, cota in COTAS.items():
            cur.execute("""SELECT a.review_id, a.order_id, a.nota, a.comentario, p.uf_cliente
                             FROM agentes.avaliacoes a JOIN agentes.pedidos p USING (order_id)
                            WHERE a.nota = %s AND length(trim(coalesce(a.comentario, ''))) >= 25
                            ORDER BY md5(a.review_id || 'fiap-fase3') LIMIT %s""", (nota, cota))
            linhas += cur.fetchall()
    with DESTINO.open("w", newline="", encoding="utf-8") as arquivo:
        escritor = csv.writer(arquivo)
        escritor.writerow(["review_id", "nota", "uf_cliente", "comentario", "sugestao_heuristica", "rotulo_humano",
                           "divergencia_humana", "caminho_humano", "observacao"])
        for l in linhas:
            texto = redigir(l["comentario"]).texto.replace("\n", " ")
            escritor.writerow([l["review_id"], l["nota"], l["uf_cliente"], texto, sugerir(texto), "", "", "", ""])
    print(f"{len(linhas)} avaliações em {DESTINO} (preencha rotulo_humano; motivos válidos: "
          "atraso, nao_recebimento, pedido_incompleto, produto_errado_ou_diferente, defeito_ou_qualidade, "
          "atendimento, outro)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
