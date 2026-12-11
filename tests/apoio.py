"""Dublês para testar agentes sem banco e sem chamadas pagas (modelo roteirizado do SDK)."""
import json
import os
from datetime import datetime

os.environ["FIAP_ESCOPO_LLM"] = "0"  # o classificador de escopo usaria a API real

from agents.testing import ScriptedModel, assistant_message, function_call  # noqa: E402
from agents.usage import Usage  # noqa: E402

from olist_agents.agentes import base  # noqa: E402

USO = Usage(requests=1, input_tokens=1000, output_tokens=200, total_tokens=1200)


def roteiro(*passos):
    """Cada passo é uma lista de itens de saída do modelo (chamadas de ferramenta ou mensagem)."""
    modelo = ScriptedModel(list(passos), default_usage=USO)
    base.MODELO_TESTE = modelo
    return modelo


def chamar(nome, args, n):
    return function_call(nome, args, call_id=f"c{n}")


def responder(dados):
    return assistant_message(json.dumps(dados, ensure_ascii=False))


PEDIDO = {
    "order_id": "pedido00000001", "status": "delivered", "comprado_em": datetime(2018, 3, 1, 10),
    "aprovado_em": datetime(2018, 3, 1, 11), "postado_em": datetime(2018, 3, 9, 12),
    "entregue_em": datetime(2018, 3, 20, 15), "prometido_para": datetime(2018, 3, 25),
    "cliente_id": "cliente0001", "uf_cliente": "AL", "itens": 1, "sellers": ["seller0001"],
    "uf_sellers": ["SP"], "categorias": ["furniture_decor"], "limite_postagem": datetime(2018, 3, 6, 23),
    "valor_itens": 120.0, "valor_frete": 30.0, "peso_total_g": 9000,
}


class DadosFalsos:
    fonte = "dados falsos"

    def __init__(self):
        self.avaliacoes = {
            "review00000001": {"review_id": "review00000001", "order_id": "pedido00000001", "nota": 1,
                               "titulo": None, "uf_cliente": "AL",
                               "comentario": "aqui consta entregue mas não recebi. meu email é ana@x.com",
                               "criada_em": datetime(2018, 3, 22), "respondida_em": datetime(2018, 3, 23)},
            "review00000005": {"review_id": "review00000005", "order_id": "pedido00000001", "nota": 5,
                               "titulo": None, "comentario": "ótimo", "uf_cliente": "AL",
                               "criada_em": datetime(2018, 3, 22), "respondida_em": None},
        }

        # chegou antes da entrega (20/03): no momento da avaliação o pedido ainda estava em transporte
        self.avaliacoes["review00000002"] = {
            "review_id": "review00000002", "order_id": "pedido00000001", "nota": 2, "titulo": None,
            "uf_cliente": "AL", "comentario": "ainda não chegou e já passou muito tempo",
            "criada_em": datetime(2018, 3, 15), "respondida_em": None}
        self.historico = [
            {"tipo": "avaliacao", "referencia": "review00000002", "momento": datetime(2018, 3, 15, 23, 59, 59)},
            {"tipo": "avaliacao", "referencia": "review00000001", "momento": datetime(2018, 3, 22, 23, 59, 59)},
        ]

    def eventos_historicos(self, apos, apos_ref="", limite=20):
        return [e for e in self.historico if (e["momento"], e["referencia"]) > (apos, apos_ref or "")][:limite]

    def avaliacao(self, review_id):
        return self.avaliacoes.get(review_id)

    def avaliacoes_negativas(self, **_):
        return [{"review_id": "review00000001", "nota": 1, "comentario": "não recebi", "uf_cliente": "AL"}]

    def pedido(self, order_id, as_of=None):
        if order_id != "pedido00000001":
            return None
        pedido = dict(PEDIDO, momento_da_simulacao=as_of)
        if as_of:
            for campo in ("postado_em", "entregue_em"):
                if pedido[campo] and pedido[campo] > as_of:
                    pedido[campo] = None
            if not pedido["entregue_em"]:
                pedido["status"] = "em_transporte" if pedido["postado_em"] else "aguardando_postagem"
        return pedido

    def historico_cliente(self, cliente_id, antes_de):
        return {"pedidos_anteriores": 0, "historico": [], "primeira_compra": True}

    def historico_seller(self, seller_id, antes_de):
        return {"pedidos_anteriores": 40, "pct_postagem_fora_prazo": 20.0, "mediana_dias_para_postar": 2.0,
                "pct_entregas_atrasadas": 9.0, "atrasos_de_postagem_ultimos_30_dias": 1}

    def taxas_base(self):
        return {"uf": {"AL": 0.239, "SP": 0.05}, "categoria": {"furniture_decor": 0.08}}

    def transporte_mediano(self, uf_seller, uf_cliente):
        return {"rota": "SP->AL", "pedidos_na_rota": 300, "mediana_dias_transporte": 12.0, "p90_dias_transporte": 21.0}

    def candidatos_risco(self, limite=40):
        return [{"order_id": "pedido00000001", "uf_cliente": "AL", "uf_seller": "SP", "rota": "entre_regioes",
                 "categoria": "furniture_decor", "mes": "2018-03-01", "atrasado": False, "atraso_dias": -5}]

    def indicadores(self, **filtros):
        if filtros.get("uf") == "RJ":
            return {"pedidos_entregues": 12350, "taxa_atraso_pct": 13.47, "nota_media": 3.87}
        return {"pedidos_entregues": 96470, "taxa_atraso_pct": 6.77, "nota_media": 4.09}

    def origem_atraso(self, **_):
        return {"atrasados": 1664, "pct_atrasos_surgidos_no_transporte": 78.2}

    def ranking(self, dimensao, metrica, **_):
        return [{"grupo": "AL", "pedidos": 397, metrica: 23.9}]

    def notas_por_atraso(self, **_):
        return [{"faixa": "atraso 4-7 dias", "pedidos": 1500, "nota_media": 2.1, "pct_notas_1_a_3": 70.0}]

    def buscar_avaliacoes(self, consulta, embed, uf=None, nota_max=3, k=8):
        return {"modo_busca": "textual", "avaliacoes_no_filtro": 2210,
                "trechos": [{"review_id": "r1", "nota": 1, "uf_cliente": uf or "RJ", "texto": "não recebi o produto"}]}

    def buscar_documentos(self, consulta, embed, k=4):
        return {"modo_busca": "textual", "trechos": [
            {"fonte": "Política de compensação ao cliente", "secao": "Limite automático",
             "texto": "Até R$ 20,00 por pedido sem aprovação humana."}]}
