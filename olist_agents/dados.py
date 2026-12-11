"""Acesso aos dados históricos da Olist (2016–2018) — somente leitura.

Todas as consultas são fixas e parametrizadas; os agentes escolhem *ferramentas* e
*parâmetros validados*, nunca SQL. Quando um caso é simulado num momento do passado
(`as_of`), os campos que ainda não existiam naquele momento são ocultados para que o
agente não "veja o futuro".
"""
from __future__ import annotations

import re
from datetime import datetime
from functools import lru_cache
from typing import Any, Callable

from . import db
from .pii import redigir

DIMENSOES = {"uf_cliente", "uf_seller", "categoria", "rota", "regiao_cliente"}
METRICAS = {"taxa_atraso", "pedidos_atrasados", "nota_media", "pct_postou_fora_prazo", "atraso_medio_dias"}
_MES = re.compile(r"^20(16|17|18)-(0[1-9]|1[0-2])$")
_UF = re.compile(r"^[A-Z]{2}$")


class ParametroInvalido(ValueError):
    """Parâmetro fora do permitido; a mensagem volta ao agente para ele corrigir."""


def _filtros(uf: str | None = None, inicio: str | None = None, fim: str | None = None,
             categoria: str | None = None, rota: str | None = None) -> tuple[str, list[Any]]:
    clausulas, params = ["TRUE"], []
    if uf:
        uf = uf.upper()
        if not _UF.match(uf):
            raise ParametroInvalido("uf deve ter duas letras, ex.: RJ")
        clausulas.append("uf_cliente = %s"); params.append(uf)
    for nome, valor, op in (("inicio", inicio, ">="), ("fim", fim, "<=")):
        if valor:
            if not _MES.match(valor):
                raise ParametroInvalido(f"{nome} deve estar no formato AAAA-MM entre 2016 e 2018")
            clausulas.append(f"mes {op} %s::date"); params.append(f"{valor}-01")
    if categoria:
        clausulas.append("categoria = %s"); params.append(categoria)
    if rota:
        if rota not in {"mesmo_estado", "mesma_regiao", "entre_regioes"}:
            raise ParametroInvalido("rota deve ser mesmo_estado, mesma_regiao ou entre_regioes")
        clausulas.append("rota = %s"); params.append(rota)
    return " AND ".join(clausulas), params


def _num(valor: Any, casas: int = 2) -> Any:
    if valor is None:
        return None
    try:
        return round(float(valor), casas)
    except (TypeError, ValueError):
        return valor


class DadosHistoricos:
    """Implementação PostgreSQL. Os testes usam um dublê com os mesmos métodos."""

    fonte = "olist_db (dataset público Olist, 2016–2018)"

    # ---- casos individuais -------------------------------------------------------
    def avaliacao(self, review_id: str) -> dict[str, Any] | None:
        with db.leitura() as cur:
            cur.execute("""SELECT a.review_id, a.order_id, a.nota, a.titulo, a.comentario,
                                  a.criada_em, a.respondida_em, p.uf_cliente
                             FROM agentes.avaliacoes a JOIN agentes.pedidos p USING (order_id)
                            WHERE a.review_id = %s LIMIT 1""", (review_id,))
            return cur.fetchone()

    def avaliacoes_negativas(self, limite: int = 30, nota_max: int = 3, uf: str | None = None,
                             busca: str | None = None, pagina: int = 0) -> list[dict[str, Any]]:
        params: list[Any] = [min(max(nota_max, 1), 3)]
        filtro = ""
        if uf:
            filtro += " AND p.uf_cliente = %s"; params.append(uf.upper())
        if busca:
            filtro += " AND a.comentario ILIKE %s"; params.append(f"%{busca}%")
        params += [min(limite, 100), max(pagina, 0) * min(limite, 100)]
        with db.leitura() as cur:
            cur.execute(f"""SELECT a.review_id, a.order_id, a.nota, a.comentario, a.criada_em::date AS criada_em,
                                   p.uf_cliente, p.status
                              FROM agentes.avaliacoes a JOIN agentes.pedidos p USING (order_id)
                             WHERE a.nota <= %s AND coalesce(trim(a.comentario), '') <> '' {filtro}
                             ORDER BY md5(a.review_id) LIMIT %s OFFSET %s""", params)
            linhas = cur.fetchall()
        for linha in linhas:
            linha["comentario"] = redigir(linha["comentario"]).texto
        return linhas

    def pedido(self, order_id: str, as_of: datetime | None = None) -> dict[str, Any] | None:
        with db.leitura() as cur:
            cur.execute("SELECT * FROM agentes.pedidos WHERE order_id = %s", (order_id,))
            pedido = cur.fetchone()
            if not pedido:
                return None
            cur.execute("""SELECT item, seller_id, uf_seller, limite_postagem, preco, frete, categoria, peso_g
                             FROM agentes.itens WHERE order_id = %s ORDER BY item""", (order_id,))
            itens = cur.fetchall()
        if as_of:
            for campo in ("postado_em", "entregue_em"):
                if pedido[campo] and pedido[campo] > as_of:
                    pedido[campo] = None
            if pedido["entregue_em"] is None:
                pedido["status"] = "em_transporte" if pedido["postado_em"] else "aguardando_postagem"
        sellers = sorted({i["seller_id"] for i in itens})
        return {
            **pedido,
            "momento_da_simulacao": as_of,
            "itens": len(itens),
            "sellers": sellers,
            "uf_sellers": sorted({i["uf_seller"] for i in itens}),
            "categorias": sorted({i["categoria"] for i in itens}),
            "limite_postagem": min((i["limite_postagem"] for i in itens), default=None),
            "valor_itens": _num(sum(float(i["preco"]) for i in itens)),
            "valor_frete": _num(sum(float(i["frete"]) for i in itens)),
            "peso_total_g": sum(i["peso_g"] or 0 for i in itens),
        }

    def historico_cliente(self, cliente_id: str, antes_de: datetime) -> dict[str, Any]:
        with db.leitura() as cur:
            cur.execute("""SELECT p.comprado_em::date AS data, p.status, min(a.nota) AS nota
                             FROM agentes.pedidos p LEFT JOIN agentes.avaliacoes a USING (order_id)
                            WHERE p.cliente_id = %s AND p.comprado_em < %s
                            GROUP BY p.order_id, p.comprado_em, p.status ORDER BY p.comprado_em""",
                        (cliente_id, antes_de))
            anteriores = cur.fetchall()
        return {"pedidos_anteriores": len(anteriores), "historico": anteriores[-5:],
                "primeira_compra": not anteriores}

    def historico_seller(self, seller_id: str, antes_de: datetime) -> dict[str, Any]:
        with db.leitura() as cur:
            cur.execute("""
                SELECT count(DISTINCT i.order_id) AS pedidos,
                       avg((p.postado_em > i.limite_postagem)::int) FILTER (WHERE p.postado_em IS NOT NULL)
                           AS pct_postagem_fora_prazo,
                       percentile_cont(0.5) WITHIN GROUP (ORDER BY p.postado_em::date - p.aprovado_em::date)
                           FILTER (WHERE p.postado_em IS NOT NULL AND p.aprovado_em IS NOT NULL) AS mediana_dias_postar,
                       avg((p.entregue_em::date > p.prometido_para::date)::int) FILTER (WHERE p.entregue_em IS NOT NULL)
                           AS pct_entregas_atrasadas,
                       count(*) FILTER (WHERE p.postado_em > i.limite_postagem
                                          AND p.comprado_em >= %s::timestamp - interval '30 days')
                           AS atrasos_postagem_30d
                  FROM agentes.itens i JOIN agentes.pedidos p USING (order_id)
                 WHERE i.seller_id = %s AND p.comprado_em < %s""", (antes_de, seller_id, antes_de))
            linha = cur.fetchone() or {}
        return {
            "pedidos_anteriores": linha.get("pedidos", 0),
            "pct_postagem_fora_prazo": _num((linha.get("pct_postagem_fora_prazo") or 0) * 100, 1),
            "mediana_dias_para_postar": _num(linha.get("mediana_dias_postar"), 1),
            "pct_entregas_atrasadas": _num((linha.get("pct_entregas_atrasadas") or 0) * 100, 1),
            "atrasos_de_postagem_ultimos_30_dias": linha.get("atrasos_postagem_30d", 0),
        }

    @lru_cache(maxsize=1)
    def taxas_base(self) -> dict[str, dict[str, float]]:
        """Taxa de atraso por UF de destino e por categoria (critérios do score de risco)."""
        with db.leitura() as cur:
            cur.execute("SELECT uf_cliente AS k, avg(atrasado::int) AS t FROM agentes.entregas GROUP BY 1")
            por_uf = {r["k"]: float(r["t"]) for r in cur.fetchall()}
            cur.execute("SELECT categoria AS k, avg(atrasado::int) AS t FROM agentes.entregas GROUP BY 1")
            por_categoria = {r["k"]: float(r["t"]) for r in cur.fetchall()}
        return {"uf": por_uf, "categoria": por_categoria}

    def transporte_mediano(self, uf_seller: str, uf_cliente: str) -> dict[str, Any]:
        with db.leitura() as cur:
            cur.execute("""SELECT count(*) AS n,
                                  percentile_cont(0.5) WITHIN GROUP (ORDER BY dias_transporte) AS mediana,
                                  percentile_cont(0.9) WITHIN GROUP (ORDER BY dias_transporte) AS p90
                             FROM agentes.entregas WHERE uf_seller = %s AND uf_cliente = %s""",
                        (uf_seller, uf_cliente))
            linha = cur.fetchone() or {}
        return {"rota": f"{uf_seller}->{uf_cliente}", "pedidos_na_rota": linha.get("n", 0),
                "mediana_dias_transporte": _num(linha.get("mediana"), 1), "p90_dias_transporte": _num(linha.get("p90"), 1)}

    def candidatos_risco(self, limite: int = 40) -> list[dict[str, Any]]:
        """Pedidos que, no dia seguinte ao limite de postagem, ainda não tinham sido postados."""
        with db.leitura() as cur:
            cur.execute("""SELECT e.order_id, e.uf_cliente, e.uf_seller, e.rota, e.categoria, e.mes,
                                  e.atrasado, e.atraso_dias
                             FROM agentes.entregas e
                            WHERE e.postou_fora_prazo AND e.sellers = 1
                            ORDER BY md5(e.order_id) LIMIT %s""", (min(limite, 100),))
            return cur.fetchall()

    def eventos_historicos(self, apos: datetime, apos_ref: str = "", limite: int = 20) -> list[dict[str, Any]]:
        """Próximos fatos do histórico que viram casos na reprodução simulada, em ordem cronológica.

        * avaliação negativa (nota 1–3, com comentário): chega no fim do dia em que foi criada;
        * pedido que passou do limite de postagem sem postar (1 seller): chega 1 dia após o limite
          (mesmo momento da simulação L1).
        O cursor é (momento, referência), estritamente depois de (apos, apos_ref).
        """
        with db.leitura(timeout_ms=15000) as cur:
            cur.execute("""
                WITH ev AS (
                    SELECT 'avaliacao'::text AS tipo, a.review_id AS referencia,
                           (a.criada_em::date + interval '1 day' - interval '1 second')::timestamp AS momento
                      FROM agentes.avaliacoes a
                     WHERE a.nota <= 3 AND coalesce(trim(a.comentario), '') <> ''
                       AND a.criada_em >= %(apos)s::timestamp - interval '1 day'
                       AND a.criada_em < %(apos)s::timestamp + interval '60 days'
                    UNION ALL
                    SELECT 'pedido'::text, e.order_id, (min(i.limite_postagem) + interval '1 day')::timestamp
                      FROM agentes.entregas e JOIN agentes.itens i USING (order_id)
                     WHERE e.postou_fora_prazo AND e.sellers = 1
                       AND e.mes >= date_trunc('month', %(apos)s::timestamp) - interval '2 months'
                       AND e.mes < %(apos)s::timestamp + interval '60 days'
                     GROUP BY e.order_id
                )
                SELECT tipo, referencia, momento FROM ev
                 WHERE (momento, referencia) > (%(apos)s::timestamp, %(ref)s)
                 ORDER BY momento, referencia LIMIT %(n)s""",
                        {"apos": apos, "ref": apos_ref or "", "n": min(max(limite, 1), 100)})
            return cur.fetchall()

    # ---- indicadores agregados ---------------------------------------------------
    def indicadores(self, **filtros: Any) -> dict[str, Any]:
        where, params = _filtros(**filtros)
        with db.leitura() as cur:
            cur.execute(f"""SELECT count(*) AS pedidos_entregues,
                                   count(*) FILTER (WHERE atrasado) AS pedidos_atrasados,
                                   100.0 * avg(atrasado::int) AS taxa_atraso_pct,
                                   avg(atraso_dias) FILTER (WHERE atrasado) AS atraso_medio_dias_entre_atrasados,
                                   avg(nota) AS nota_media,
                                   100.0 * avg((nota <= 3)::int) FILTER (WHERE nota IS NOT NULL) AS pct_notas_1_a_3,
                                   100.0 * avg(postou_fora_prazo::int) AS pct_postou_fora_prazo,
                                   avg(dias_prometidos) AS prazo_prometido_medio_dias,
                                   avg(dias_transporte) AS transporte_medio_dias
                              FROM agentes.entregas WHERE {where}""", params)
            linha = cur.fetchone()
        return {k: _num(v) for k, v in linha.items()}

    def origem_atraso(self, **filtros: Any) -> dict[str, Any]:
        where, params = _filtros(**filtros)
        with db.leitura() as cur:
            cur.execute(f"""SELECT count(*) FILTER (WHERE atrasado) AS atrasados,
                                   100.0 * avg(postou_fora_prazo::int) FILTER (WHERE atrasado)
                                       AS pct_atrasos_com_postagem_fora_prazo,
                                   100.0 * avg((NOT postou_fora_prazo)::int) FILTER (WHERE atrasado)
                                       AS pct_atrasos_surgidos_no_transporte,
                                   100.0 * avg(atrasado::int) FILTER (WHERE postou_fora_prazo)
                                       AS taxa_atraso_quando_seller_posta_fora_prazo,
                                   100.0 * avg(atrasado::int) FILTER (WHERE NOT postou_fora_prazo)
                                       AS taxa_atraso_quando_seller_posta_no_prazo,
                                   percentile_cont(0.5) WITHIN GROUP (ORDER BY dias_transporte)
                                       FILTER (WHERE atrasado) AS transporte_mediano_atrasados,
                                   percentile_cont(0.5) WITHIN GROUP (ORDER BY dias_transporte)
                                       FILTER (WHERE NOT atrasado) AS transporte_mediano_no_prazo
                              FROM agentes.entregas WHERE {where}""", params)
            linha = cur.fetchone()
        return {k: _num(v, 1) for k, v in linha.items()}

    def ranking(self, dimensao: str, metrica: str, minimo_pedidos: int = 100, top: int = 10,
                **filtros: Any) -> list[dict[str, Any]]:
        if dimensao not in DIMENSOES:
            raise ParametroInvalido(f"dimensao deve ser uma de {sorted(DIMENSOES)}")
        if metrica not in METRICAS:
            raise ParametroInvalido(f"metrica deve ser uma de {sorted(METRICAS)}")
        expressoes = {
            "taxa_atraso": "100.0 * avg(atrasado::int)",
            "pedidos_atrasados": "count(*) FILTER (WHERE atrasado)",
            "nota_media": "avg(nota)",
            "pct_postou_fora_prazo": "100.0 * avg(postou_fora_prazo::int)",
            "atraso_medio_dias": "avg(atraso_dias) FILTER (WHERE atrasado)",
        }
        where, params = _filtros(**filtros)
        ordem = "ASC" if metrica == "nota_media" else "DESC"
        with db.leitura() as cur:
            cur.execute(f"""SELECT {dimensao} AS grupo, count(*) AS pedidos, {expressoes[metrica]} AS valor
                              FROM agentes.entregas WHERE {where}
                             GROUP BY 1 HAVING count(*) >= %s
                             ORDER BY 3 {ordem} NULLS LAST LIMIT %s""",
                        [*params, max(int(minimo_pedidos), 30), min(int(top), 20)])
            linhas = cur.fetchall()
        return [{"grupo": l["grupo"], "pedidos": l["pedidos"], metrica: _num(l["valor"])} for l in linhas]

    def notas_por_atraso(self, **filtros: Any) -> list[dict[str, Any]]:
        where, params = _filtros(**filtros)
        with db.leitura() as cur:
            cur.execute(f"""SELECT CASE WHEN atraso_dias < 0 THEN '1 antes do prazo'
                                        WHEN atraso_dias = 0 THEN '2 no dia'
                                        WHEN atraso_dias <= 3 THEN '3 atraso 1-3 dias'
                                        WHEN atraso_dias <= 7 THEN '4 atraso 4-7 dias'
                                        WHEN atraso_dias <= 15 THEN '5 atraso 8-15 dias'
                                        ELSE '6 atraso >15 dias' END AS faixa,
                                   count(*) AS pedidos, avg(nota) AS nota_media,
                                   100.0 * avg((nota <= 3)::int) AS pct_notas_1_a_3
                              FROM agentes.entregas WHERE {where} AND nota IS NOT NULL
                             GROUP BY 1 ORDER BY 1""", params)
            linhas = cur.fetchall()
        return [{"faixa": l["faixa"][2:], "pedidos": l["pedidos"], "nota_media": _num(l["nota_media"]),
                 "pct_notas_1_a_3": _num(l["pct_notas_1_a_3"], 1)} for l in linhas]

    # ---- base de conhecimento (RAG) ---------------------------------------------
    def buscar_avaliacoes(self, consulta: str, embed: Callable[[str], list[float]] | None,
                          uf: str | None = None, nota_max: int = 3, k: int = 8) -> dict[str, Any]:
        """Busca semântica (pgvector) nos comentários negativos; sem embeddings, busca textual."""
        filtro, params = "nota <= %s", [min(max(nota_max, 1), 3)]
        if uf:
            filtro += " AND uf_cliente = %s"; params.append(uf.upper())
        with db.leitura() as cur:
            cur.execute(f"SELECT count(*) AS n, count(embedding) AS com_vetor FROM conhecimento.avaliacoes WHERE {filtro}",
                        params)
            total = cur.fetchone()
            modo = "semantica" if embed and total["com_vetor"] else "textual"
            if modo == "semantica":
                vetor = "[" + ",".join(f"{x:.6f}" for x in embed(consulta)) + "]"
                cur.execute(f"""SELECT review_id, nota, uf_cliente, texto,
                                       round((1 - (embedding <=> %s::vector))::numeric, 3) AS similaridade
                                  FROM conhecimento.avaliacoes WHERE {filtro} AND embedding IS NOT NULL
                                 ORDER BY embedding <=> %s::vector LIMIT %s""",
                            [vetor, *params, vetor, min(k, 15)])
            else:
                cur.execute(f"""SELECT review_id, nota, uf_cliente, texto,
                                       ts_rank(to_tsvector('portuguese', texto),
                                               websearch_to_tsquery('portuguese', %s)) AS similaridade
                                  FROM conhecimento.avaliacoes WHERE {filtro}
                                   AND to_tsvector('portuguese', texto) @@ websearch_to_tsquery('portuguese', %s)
                                 ORDER BY 5 DESC LIMIT %s""", [consulta, *params, consulta, min(k, 15)])
            trechos = cur.fetchall()
        return {"modo_busca": modo, "avaliacoes_no_filtro": total["n"], "trechos": trechos}

    def buscar_documentos(self, consulta: str, embed: Callable[[str], list[float]] | None,
                          k: int = 4) -> dict[str, Any]:
        with db.leitura() as cur:
            cur.execute("SELECT count(embedding) AS n FROM conhecimento.documentos")
            modo = "semantica" if embed and cur.fetchone()["n"] else "textual"
            if modo == "semantica":
                vetor = "[" + ",".join(f"{x:.6f}" for x in embed(consulta)) + "]"
                cur.execute("""SELECT fonte, secao, texto, round((1 - (embedding <=> %s::vector))::numeric, 3) AS similaridade
                                 FROM conhecimento.documentos WHERE embedding IS NOT NULL
                                ORDER BY embedding <=> %s::vector LIMIT %s""", (vetor, vetor, min(k, 8)))
            else:
                cur.execute("""SELECT fonte, secao, texto,
                                      ts_rank(to_tsvector('portuguese', texto), plainto_tsquery('portuguese', %s)) AS similaridade
                                 FROM conhecimento.documentos ORDER BY 4 DESC LIMIT %s""", (consulta, min(k, 8)))
            return {"modo_busca": modo, "trechos": cur.fetchall()}
