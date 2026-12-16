"""Fila de casos: triagem na chegada, fila pela prioridade do Executivo, paralelismo e orçamento (sem custo)."""
import threading
import time
import unittest
from datetime import datetime
from unittest.mock import patch

from tests.apoio import DadosFalsos, roteiro
from tests.test_agentes import J1_OK, _passos_j1
from tests.test_triagem import AVALIACAO_ENCAMINHAR, L3_OK, TRIAGEM_J1, TRIAGEM_L3, _e0, _e3, _l3

from olist_agents.config import settings
from olist_agents.fila import FilaDeCasos
from olist_agents.fluxos import Orquestrador
from olist_agents.registro import RegistroMemoria
from olist_agents.reproducao import ReprodutorHistorico

E3_L3 = dict(AVALIACAO_ENCAMINHAR, quem_decide="CX", resumo="Sem atraso confirmado; CX decide a resposta.")


class FilaComAgentes(unittest.TestCase):
    def setUp(self):
        self.registro = RegistroMemoria()
        self.orq = Orquestrador(self.registro, DadosFalsos())
        self.fila = FilaDeCasos(self.orq, trabalhadores=2, reserva_usd=0.03)

    def _tipos(self, caso_id):
        return [e["tipo"] for e in self.registro.listar_eventos(caso_id)]

    def test_executivo_tria_tudo_e_a_fila_segue_a_prioridade_dele(self):
        # chega primeiro um caso que o Executivo vai classificar como média, depois um de prioridade alta
        media, _ = self.orq.receber_avaliacao("review00000002", "demo")
        alta, _ = self.orq.receber_avaliacao("review00000001", "demo")
        roteiro(*_e0(TRIAGEM_L3), *_e0(TRIAGEM_J1, n=110),
                *_passos_j1(J1_OK), *_e3(AVALIACAO_ENCAMINHAR),
                *_l3(L3_OK), *_e3(E3_L3, n=210))

        # 1º e 2º ciclos: triagem de tudo o que chegou, na ordem de chegada
        self.assertTrue(self.fila.executar_um())
        self.assertTrue(self.fila.executar_um())
        self.assertEqual(self.registro.retrato_da_fila()["aguardando_investigacao"], 2)
        for caso in (media, alta):
            atual = self.registro.obter_caso(caso["id"])
            self.assertEqual((atual["status"], atual["etapa"]), ("delegado", "na_fila"))
            self.assertIn("fila.entrou", self._tipos(caso["id"]))
            self.assertNotIn("delegacao.enviada", self._tipos(caso["id"]))

        # 3º ciclo: o caso de prioridade alta passa na frente, mesmo tendo chegado depois
        self.assertTrue(self.fila.executar_um())
        self.assertEqual(self.registro.obter_caso(alta["id"])["status"], "aguardando_humano")
        self.assertEqual(self.registro.obter_caso(media["id"])["etapa"], "na_fila")
        saiu = [e for e in self.registro.listar_eventos(alta["id"]) if e["tipo"] == "fila.saiu"][0]
        self.assertEqual(saiu["dados"]["prioridade"], "alta")

        self.assertTrue(self.fila.executar_um())
        self.assertEqual(self.registro.obter_caso(media["id"])["status"], "aguardando_humano")
        self.assertFalse(self.fila.executar_um())  # fila vazia
        # a delegação usa a triagem feita na chegada (mesma execução E0)
        sol = self.registro.listar_solicitacoes(alta["id"])[0]
        e0 = [e for e in self.registro.listar_execucoes(alta["id"]) if e["modo"] == "E0"][0]
        self.assertEqual(sol["execucao_origem_id"], e0["id"])

    def test_reserva_de_orcamento_segura_a_fila(self):
        caso, _ = self.orq.receber_avaliacao("review00000001", "demo")
        with patch.object(self.registro, "gasto_total", return_value=settings.budget_usd - 0.01):
            self.assertFalse(self.fila.executar_um())
        self.assertTrue(self.fila.estado()["sem_orcamento"])
        self.assertEqual(self.registro.obter_caso(caso["id"])["status"], "recebido")

    def test_dois_trabalhadores_nunca_pegam_o_mesmo_caso(self):
        caso, _ = self.orq.receber_avaliacao("review00000001", "demo")
        primeiro = self.orq.proximo_para_triagem()
        self.assertEqual(primeiro["id"], caso["id"])
        self.assertIsNone(self.orq.proximo_para_triagem())

    def test_recupera_casos_depois_de_reinicio(self):
        triando, _ = self.orq.receber_avaliacao("review00000001", "demo")
        self.registro.atualizar_caso(triando["id"], status="em_triagem", etapa="triagem")
        saindo, _ = self.orq.receber_avaliacao("review00000002", "demo")
        self.registro.atualizar_caso(saindo["id"], status="delegado", etapa="saindo_da_fila")
        investigando = self.registro.criar_caso("pedido", "Pedido x", "demo", referencia="p9", status="em_investigacao",
                                                etapa="investigacao_L1")
        self.fila.recuperar()
        self.assertEqual(self.registro.obter_caso(triando["id"])["status"], "recebido")
        self.assertEqual(self.registro.obter_caso(saindo["id"])["etapa"], "na_fila")
        self.assertEqual(self.registro.obter_caso(investigando["id"])["status"], "falhou")
        self.assertIn("fila.retomado", self._tipos(triando["id"]))
        self.assertIn("caso.falhou", self._tipos(investigando["id"]))


class OrquestradorLento:
    """Dublê: cada triagem leva 0,2 s; mede quantas rodam ao mesmo tempo."""

    def __init__(self, n):
        self.registro = RegistroMemoria()
        self._casos = [{"id": f"c{i}"} for i in range(n)]
        self._trava = threading.Lock()
        self.ao_mesmo_tempo = self.maximo = self.feitos = 0

    def proximo_para_triagem(self, caso_id=None):
        with self._trava:
            return self._casos.pop(0) if self._casos else None

    def proximo_para_investigacao(self, caso_id=None):
        return None

    def triar(self, caso):
        with self._trava:
            self.ao_mesmo_tempo += 1
            self.maximo = max(self.maximo, self.ao_mesmo_tempo)
        time.sleep(0.2)
        with self._trava:
            self.ao_mesmo_tempo -= 1
            self.feitos += 1


class Paralelismo(unittest.TestCase):
    def test_vinte_casos_com_quatro_trabalhadores(self):
        orq = OrquestradorLento(20)
        fila = FilaDeCasos(orq, trabalhadores=4, reserva_usd=0.0)
        inicio = time.monotonic()
        fila.iniciar()
        fila.acordar()
        while orq.feitos < 20 and time.monotonic() - inicio < 5:
            time.sleep(0.02)
        fila.parar()
        self.assertEqual(orq.feitos, 20)
        self.assertEqual(orq.maximo, 4)
        self.assertLess(time.monotonic() - inicio, 20 * 0.2 / 2)  # bem mais rápido que um por vez (4 s)


class ChegadaEmLote(unittest.TestCase):
    def test_com_fila_o_passo_so_faz_chegar_e_acorda_os_trabalhadores(self):
        registro = RegistroMemoria()
        orq = Orquestrador(registro, DadosFalsos())

        class FilaEspia:
            acordou = 0

            def acordar(self):
                FilaEspia.acordou += 1

        rep = ReprodutorHistorico(orq, FilaEspia())
        rodada = rep.iniciar(datetime(2018, 3, 1), "demo", limite=2, intervalo_s=0, automatico=False)
        self.assertTrue(rep.passo(rodada["id"]))
        self.assertFalse(rep.passo(rodada["id"]))
        final = registro.obter_rodada(rodada["id"])
        self.assertEqual((final["status"], final["processados"], final["motivo_fim"]),
                         ("concluida", 2, "chegaram os 2 casos"))
        casos = registro.listar_casos(rodada_id=rodada["id"])
        self.assertEqual([c["status"] for c in casos], ["recebido", "recebido"])  # ninguém atendeu ainda
        self.assertEqual(FilaEspia.acordou, 2)


if __name__ == "__main__":
    unittest.main()


class FilaDeDecisoesSoDaOperacao(unittest.TestCase):
    def test_casos_de_experimento_ficam_fora_das_decisoes(self):
        registro = RegistroMemoria()
        real = registro.criar_caso("avaliacao", "real", "demo", referencia="r1")
        teste = registro.criar_caso("avaliacao", "teste", "avaliacao-automatica", referencia="r2")
        for caso in (real, teste):
            registro.criar_aprovacao(caso["id"], "CX", "decidir", {})
        todas = {a["caso_id"] for a in registro.listar_aprovacoes(status="pendente")}
        operacao = {a["caso_id"] for a in registro.listar_aprovacoes(status="pendente", so_operacao=True)}
        self.assertEqual(todas, {real["id"], teste["id"]})  # o experimento continua registrado
        self.assertEqual(operacao, {real["id"]})            # mas não pede decisão a ninguém
