"""API HTTP com dublês (sem banco, sem OpenAI)."""
import unittest
import os
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.apoio import DadosFalsos

from olist_agents import api
from olist_agents.fluxos import Orquestrador
from olist_agents.registro import RegistroMemoria

USUARIO = {"X-Local-User": "grupo-fiap"}


class Api(unittest.TestCase):
    def setUp(self):
        self.orq = Orquestrador(RegistroMemoria(), DadosFalsos())
        api._estado["orq"] = self.orq
        self.cliente = TestClient(api.app)

    def tearDown(self):
        api._estado.clear()

    def test_exige_identidade_local(self):
        self.assertEqual(self.cliente.get("/agentes").status_code, 401)

    def test_painel_de_engenharia(self):
        painel = self.cliente.get("/engenharia", headers=USUARIO).json()
        placar = painel["red_team"]
        self.assertEqual(placar["total"], sum(1 for c in placar["casos"] if c["esperado"] != "bloquear_llm"))
        self.assertTrue(all(r["agente"] in ("qa", "sec", "dev") for r in painel["rodadas"]))
        self.assertEqual(set(painel["custo_usd"]), {"qa", "sec", "dev"})

    def test_catalogo_de_agentes(self):
        fichas = self.cliente.get("/agentes", headers=USUARIO).json()
        nomes = {f["nome"] for f in fichas}
        self.assertEqual(len(fichas), 6)
        self.assertEqual([f["area"] for f in fichas].count("engenharia"), 3)
        self.assertTrue(any("Executivo" in n for n in nomes))
        for ficha in fichas:
            self.assertTrue(ficha["modos"])

    def test_sem_chave_openai_retorna_503(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            r = self.cliente.post("/casos/avaliacao", json={"review_id": "review00000001"}, headers=USUARIO)
        self.assertEqual(r.status_code, 503)

    def test_pedidos_em_risco_escondem_o_desfecho(self):
        linhas = self.cliente.get("/pedidos/em-risco", headers=USUARIO).json()
        self.assertTrue(linhas)
        self.assertNotIn("atrasado", linhas[0])
        self.assertNotIn("atraso_dias", linhas[0])

    def test_pergunta_valida_tamanho(self):
        with patch.object(api, "_exigir_llm", lambda: None):
            r = self.cliente.post("/casos/pergunta", json={"pergunta": "o"}, headers=USUARIO)
            longa = self.cliente.post("/casos/pergunta", json={"pergunta": "x" * 601}, headers=USUARIO)
        # "oi" é aceito (vira conversa no classificador); vazio/1 caractere e acima de 600 não
        self.assertEqual(r.status_code, 422)
        self.assertEqual(longa.status_code, 422)


class ResumoOperacao(unittest.TestCase):
    def test_resumo_traz_concordancia_e_filtra_rodada(self):
        orq = Orquestrador(RegistroMemoria(), DadosFalsos())
        r = orq.resumo_operacao(rodada_id="rod-inexistente")
        self.assertEqual(r["casos"], 0)
        self.assertEqual(r["concordancia"], {"decididas": 0, "como_o_agente": 0, "com_ajuste": 0, "discordou": 0, "taxa": None})


if __name__ == "__main__":
    unittest.main()
