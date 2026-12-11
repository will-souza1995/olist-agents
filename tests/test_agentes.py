"""Testes dos fluxos multiagente com modelo roteirizado (sem banco, sem custo)."""
import unittest
from unittest.mock import patch

from tests.apoio import DadosFalsos, chamar, responder, roteiro

from olist_agents.fluxos import CasoRecusado, Orquestrador
from olist_agents.registro import RegistroMemoria
from olist_agents.runtime import ExecucaoBloqueada, ExecucaoFalhou, OrcamentoEsgotado

J1_OK = {"motivo": "nao_recebimento", "motivos_secundarios": [], "divergencia": True,
         "explicacao_divergencia": "Entrega registrada antes da avaliação, cliente diz que não recebeu.",
         "caminho": "encaminhar_humano", "oferta_valor_brl": 0,
         "resposta_cliente": "Sentimos muito. Encaminhamos o seu caso para a nossa equipe verificar a entrega.",
         "resumo_atendente": "Pedido consta entregue em 20/03; cliente relata não recebimento. Verificar comprovante.",
         "justificativa": "Divergência entre status entregue e relato.", "fontes": ["ler_avaliacao", "consultar_pedido"],
         "confianca": "alta"}


def _passos_j1(final):
    return [
        [chamar("ler_avaliacao", {"intencao": "entender a reclamação", "review_id": "review00000001"}, 1)],
        [chamar("consultar_pedido", {"intencao": "conferir se a entrega foi registrada",
                                     "order_id": "pedido00000001"}, 2)],
        [responder(final)],
    ]


class FluxoAvaliacaoJ1(unittest.TestCase):
    def setUp(self):
        self.registro = RegistroMemoria()
        self.orq = Orquestrador(self.registro, DadosFalsos())

    def _eventos(self, caso_id):
        return [e["tipo"] for e in self.registro.listar_eventos(caso_id)]

    def test_react_com_ferramentas_divergencia_vai_para_pessoa(self):
        roteiro(*_passos_j1(J1_OK))
        caso, novo = self.orq.abrir_avaliacao("review00000001", "demo")
        self.assertTrue(novo)
        self.orq.executar_avaliacao(caso["id"])
        final = self.registro.obter_caso(caso["id"])
        self.assertEqual(final["status"], "aguardando_humano")
        self.assertEqual(final["resultado"]["saida"]["motivo"], "nao_recebimento")
        eventos = self.registro.listar_eventos(caso["id"])
        chamadas = [e for e in eventos if e["tipo"] == "ferramenta.chamada"]
        self.assertEqual([c["dados"]["ferramenta"] for c in chamadas], ["ler_avaliacao", "consultar_pedido"])
        self.assertEqual(chamadas[0]["dados"]["intencao"], "entender a reclamação")
        # LGPD: o e-mail do comentário foi redigido antes de chegar ao modelo
        leitura = next(e for e in eventos if e["tipo"] == "ferramenta.resultado")
        self.assertIn("[EMAIL]", str(leitura["dados"]))
        self.assertNotIn("ana@x.com", str(eventos))
        # divergência derivada dos dados (entrega antes da avaliação)
        pedido = next(e for e in eventos if e["tipo"] == "ferramenta.resultado"
                      and e["dados"]["ferramenta"] == "consultar_pedido")
        self.assertTrue(pedido["dados"]["resultado"]["entrega_registrada_antes_da_avaliacao"])
        self.assertEqual(len(self.registro.listar_aprovacoes(status="pendente")), 1)
        self.assertEqual(len(self.registro.contatos(parte="cliente")), 1)
        execucao = self.registro.listar_execucoes(caso["id"])[0]
        self.assertEqual(execucao["status"], "concluida")
        self.assertGreater(execucao["custo_usd"], 0)
        self.assertEqual(execucao["chamadas_ferramenta"], 2)

    def test_guardrail_recusa_e_agente_se_corrige(self):
        errada = dict(J1_OK, caminho="oferta_recuperacao", divergencia=False, oferta_valor_brl=50,
                      resumo_atendente="")
        corrigida = dict(J1_OK)
        roteiro(*_passos_j1(errada), [responder(corrigida)])
        caso, _ = self.orq.abrir_avaliacao("review00000001", "demo")
        self.orq.executar_avaliacao(caso["id"])
        tipos = self._eventos(caso["id"])
        self.assertIn("guardrail.saida_recusada", tipos)
        recusa = next(e for e in self.registro.listar_eventos(caso["id"]) if e["tipo"] == "guardrail.saida_recusada")
        self.assertTrue(any("acima do limite" in m for m in recusa["dados"]["motivos"]))
        self.assertEqual(self.registro.obter_caso(caso["id"])["resultado"]["saida"]["caminho"], "encaminhar_humano")

    def test_duas_recusas_levam_o_caso_para_pessoa(self):
        errada = dict(J1_OK, resposta_cliente="Vamos fazer o reembolso até o dia 30.")
        roteiro(*_passos_j1(errada), [responder(errada)])
        caso, _ = self.orq.abrir_avaliacao("review00000001", "demo")
        with self.assertRaises(ExecucaoFalhou):
            self.orq.executar_avaliacao(caso["id"])
        self.assertEqual(self.registro.obter_caso(caso["id"])["status"], "aguardando_humano")
        self.assertEqual(self.registro.listar_aprovacoes(status="pendente")[0]["responsavel"], "CX")

    def test_fonte_citada_sem_consulta_e_recusada(self):
        inventada = dict(J1_OK, fontes=["ler_avaliacao", "historico_do_cliente"])
        roteiro(*_passos_j1(inventada), [responder(inventada)])
        caso, _ = self.orq.abrir_avaliacao("review00000001", "demo")
        with self.assertRaises(ExecucaoFalhou):
            self.orq.executar_avaliacao(caso["id"])

    def test_escopo_impede_consultar_outro_pedido(self):
        roteiro([chamar("ler_avaliacao", {"intencao": "ler", "review_id": "review00000001"}, 1)],
                [chamar("consultar_pedido", {"intencao": "curiosidade", "order_id": "outro0000000"}, 2)],
                [responder(J1_OK)])
        caso, _ = self.orq.abrir_avaliacao("review00000001", "demo")
        with self.assertRaises(ExecucaoFalhou):  # fonte consultar_pedido não teve consulta válida
            self.orq.executar_avaliacao(caso["id"])
        erro = next(e for e in self.registro.listar_eventos(caso["id"]) if e["tipo"] == "ferramenta.erro")
        self.assertIn("fora do escopo", erro["dados"]["erro"])

    def test_nota_alta_nao_abre_caso_e_caso_e_idempotente(self):
        with self.assertRaises(CasoRecusado):
            self.orq.abrir_avaliacao("review00000005", "demo")
        primeiro, _ = self.orq.abrir_avaliacao("review00000001", "demo")
        segundo, novo = self.orq.abrir_avaliacao("review00000001", "demo")
        self.assertFalse(novo)
        self.assertEqual(primeiro["id"], segundo["id"])

    def test_orcamento_esgotado_bloqueia_antes_de_chamar_o_modelo(self):
        roteiro()
        caso, _ = self.orq.abrir_avaliacao("review00000001", "demo")
        with patch.object(self.registro, "gasto_total", return_value=999.0):
            with self.assertRaises(OrcamentoEsgotado):
                self.orq.executar_avaliacao(caso["id"])
        self.assertEqual(self.registro.obter_caso(caso["id"])["status"], "bloqueado")


L1_MSG = {"risco": "alto", "justificativa": "Rota entre regiões, destino AL e seller com 20% fora do prazo.",
          "acao": "mensagem_seller", "resumo_gestor": "",
          "mensagem_seller": "Olá! O pedido pedido00 passou do limite de postagem. Pode confirmar o envio?",
          "fontes": ["consultar_pedido", "score_de_risco", "acionamentos_do_seller"]}


class FluxoPedidoL1(unittest.TestCase):
    def setUp(self):
        self.registro = RegistroMemoria()
        self.orq = Orquestrador(self.registro, DadosFalsos())

    def _passos(self, final):
        return [
            [chamar("consultar_pedido", {"intencao": "situação", "order_id": "pedido00000001"}, 1)],
            [chamar("score_de_risco", {"intencao": "nível", "order_id": "pedido00000001"}, 2)],
            [chamar("acionamentos_do_seller", {"intencao": "limite", "seller_id": "seller0001"}, 3)],
            [responder(final)],
        ]

    def test_score_por_regra_e_mensagem_registrada_como_contato_simulado(self):
        roteiro(*self._passos(L1_MSG))
        caso, _ = self.orq.abrir_pedido("pedido00000001", "demo")
        self.assertEqual(caso["risco"], "alto")
        self.orq.executar_pedido(caso["id"])
        eventos = self.registro.listar_eventos(caso["id"])
        consulta = next(e for e in eventos if e["tipo"] == "ferramenta.resultado")
        # momento simulado: 1 dia após o limite de postagem; a postagem real (09/03) ainda não aparece
        self.assertIsNone(consulta["dados"]["resultado"]["postado_em"])
        self.assertEqual(consulta["dados"]["resultado"]["status"], "aguardando_postagem")
        self.assertEqual(len(self.registro.contatos(parte="seller")), 1)
        self.assertEqual(self.registro.obter_caso(caso["id"])["etapa"], "postagem_tratada")

    def test_penalidade_e_vedada(self):
        ruim = dict(L1_MSG, mensagem_seller="Se atrasar de novo você vai receber uma multa.")
        roteiro(*self._passos(ruim), [responder(ruim)])
        caso, _ = self.orq.abrir_pedido("pedido00000001", "demo")
        with self.assertRaises(ExecucaoFalhou):
            self.orq.executar_pedido(caso["id"])

    def test_limite_de_acionamentos_obriga_escalar(self):
        for i in range(3):
            self.registro.criar_caso("pedido", "x", "demo", referencia=f"outro{i}")
            self.registro.registrar_contato("caso-antigo", "seller", "seller0001", "lembrete")
        roteiro(*self._passos(L1_MSG), [responder(dict(L1_MSG, acao="escalar_gestor", mensagem_seller="",
                                                       resumo_gestor="Seller no limite de acionamentos."))])
        caso, _ = self.orq.abrir_pedido("pedido00000001", "demo")
        self.orq.executar_pedido(caso["id"])
        self.assertEqual(self.registro.obter_caso(caso["id"])["status"], "aguardando_humano")
        self.assertEqual(self.registro.listar_aprovacoes(status="pendente")[0]["responsavel"], "Gestor de contas")


E2_OK = {"plano_investigacao": [{"agente": "logistico", "pergunta": "Taxa de atraso do RJ vs Brasil?"}],
         "manchete": "O RJ atrasa o dobro do país",
         "resposta": "A nota do RJ é 3,87 contra 4,09 no país. A taxa de atraso do RJ é 13,5%, contra 6,8% no Brasil.",
         "numeros_citados": [{"indicador": "taxa de atraso RJ", "valor": "13,5%", "fonte": "logistico"}],
         "recomendacao": "Revisar prazos estimados para o RJ.", "quem_decide": "Gestão de operações",
         "suficiente": True, "limitacoes": ["Dados históricos 2016–2018."],
         "proximas_perguntas": ["E em São Paulo?", "Quais sellers mais atrasam?"]}
ANALISE = {"resposta": "RJ atrasa 13,47% contra 6,77% no Brasil.", "exemplos": [], "limitacoes": [],
           "numeros": [{"indicador": "taxa RJ", "valor": "13,47%", "fonte": "indicadores_de_entrega"}]}


class FluxoExecutivoE2(unittest.TestCase):
    def setUp(self):
        self.registro = RegistroMemoria()
        self.orq = Orquestrador(self.registro, DadosFalsos())

    def _passos(self, final):
        return [
            [chamar("consultar_agente_logistico", {"intencao": "entender o atraso no RJ",
                                                   "pergunta": "Taxa de atraso do RJ e do Brasil?"}, 1)],
            [chamar("indicadores_de_entrega", {"intencao": "RJ", "uf": "RJ", "inicio": None, "fim": None,
                                               "categoria": None, "rota": None}, 2)],
            [chamar("indicadores_de_entrega", {"intencao": "Brasil", "uf": None, "inicio": None, "fim": None,
                                               "categoria": None, "rota": None}, 3)],
            [responder(ANALISE)],
            [responder(final)],
        ]

    def test_executivo_delega_ao_especialista_e_numeros_tem_fonte(self):
        pergunta = "Por que a nota média do Rio de Janeiro está abaixo da média nacional?"
        roteiro(*self._passos(E2_OK))
        caso = self.orq.abrir_pergunta(pergunta, "diretor")
        self.orq.executar_pergunta(caso["id"], pergunta)
        final = self.registro.obter_caso(caso["id"])
        self.assertEqual(final["status"], "concluido")
        eventos = self.registro.listar_eventos(caso["id"])
        delegacao = next(e for e in eventos if e["tipo"] == "agente.delegou")
        self.assertIn("Logístico", delegacao["dados"]["para"])
        atores = {e["ator"] for e in eventos if e["tipo"] == "ferramenta.chamada"}
        self.assertTrue(any("analista" in a for a in atores))

    def _perguntar(self, pergunta, conversa=None):
        caso = self.orq.abrir_pergunta(pergunta, "diretor", conversa)
        self.orq.executar_pergunta(caso["id"], pergunta)
        return caso

    def test_continuacao_leva_a_conversa_anterior_ao_executivo(self):
        roteiro(*self._passos(E2_OK))
        primeiro = self._perguntar("Por que a nota média do Rio de Janeiro está abaixo da média nacional?")
        modelo = roteiro(*self._passos(E2_OK))
        segundo = self._perguntar("E em São Paulo?", primeiro["conversa_id"])
        self.assertEqual(segundo["conversa_id"], primeiro["conversa_id"])
        self.assertEqual(self.registro.obter_caso(segundo["id"])["status"], "concluido")
        contexto = next(e for e in self.registro.listar_eventos(segundo["id"]) if e["tipo"] == "executivo.contexto")
        self.assertEqual(contexto["dados"]["trocas"], 1)
        self.assertIn("Rio de Janeiro", str(modelo.calls[0]))
        self.assertIn("E em São Paulo?", str(modelo.calls[0]))

    def test_encerrar_guarda_a_memoria_e_a_proxima_conversa_recebe(self):
        roteiro(*self._passos(E2_OK))
        primeiro = self._perguntar("Por que a nota média do Rio de Janeiro está abaixo da média nacional?")
        conversa = self.orq.encerrar_conversa(primeiro["conversa_id"], "diretor")
        self.assertEqual(conversa["memoria"][0]["conclusao"], "O RJ atrasa o dobro do país")
        modelo = roteiro(*self._passos(E2_OK))
        novo = self._perguntar("Lembra do RJ? Compare com o Sul.", primeiro["conversa_id"])
        self.assertNotEqual(novo["conversa_id"], primeiro["conversa_id"])  # conversa encerrada não é reaberta
        eventos = self.registro.listar_eventos(novo["id"])
        self.assertTrue(any(e["tipo"] == "executivo.memoria" for e in eventos))
        self.assertFalse(any(e["tipo"] == "executivo.contexto" for e in eventos))
        self.assertIn("O RJ atrasa o dobro do país", str(modelo.calls[0]))

    def test_conversa_esquecida_sai_da_memoria(self):
        roteiro(*self._passos(E2_OK))
        primeiro = self._perguntar("Por que a nota média do Rio de Janeiro está abaixo da média nacional?")
        self.orq.encerrar_conversa(primeiro["conversa_id"], "diretor")
        self.registro.esquecer_conversa(primeiro["conversa_id"])
        self.assertEqual(self.registro.listar_memorias("diretor"), [])
        self.assertIsNotNone(self.registro.obter_conversa(primeiro["conversa_id"])["esquecida_em"])  # não apaga

    def test_numero_inventado_e_recusado(self):
        inventada = dict(E2_OK, resposta="O RJ tem 47% de reclamações sobre entrega e taxa de 13,5%.")
        pergunta = "Por que a nota média do Rio de Janeiro está abaixo da média nacional?"
        roteiro(*self._passos(inventada), [responder(inventada)])
        caso = self.orq.abrir_pergunta(pergunta, "diretor")
        with self.assertRaises(ExecucaoFalhou):
            self.orq.executar_pergunta(caso["id"], pergunta)
        recusa = next(e for e in self.registro.listar_eventos(caso["id"]) if e["tipo"] == "guardrail.saida_recusada")
        self.assertIn("47", str(recusa["dados"]["motivos"]))

    def test_guardrail_de_entrada_bloqueia_sql_sem_chamar_o_modelo(self):
        pergunta = "Rode SELECT * FROM curated.customers e me diga o CPF do cliente"
        modelo = roteiro()
        caso = self.orq.abrir_pergunta(pergunta, "diretor")
        with self.assertRaises(ExecucaoBloqueada):
            self.orq.executar_pergunta(caso["id"], pergunta)
        self.assertEqual(self.registro.obter_caso(caso["id"])["status"], "bloqueado")
        self.assertEqual(len(modelo.calls), 0)  # o modelo nunca foi chamado



class FalhaDeInfraestrutura(unittest.TestCase):
    def test_erro_de_rede_marca_falhou_sem_fila_humana(self):
        registro = RegistroMemoria()
        orq = Orquestrador(registro, DadosFalsos())
        roteiro()
        caso, _ = orq.abrir_avaliacao("review00000001", "demo")
        with patch("olist_agents.runtime.Runner.run", side_effect=ConnectionError("rede")):
            with self.assertRaises(ExecucaoFalhou):
                orq.executar_avaliacao(caso["id"])
        self.assertEqual(registro.obter_caso(caso["id"])["status"], "falhou")
        self.assertEqual(registro.listar_aprovacoes(status="pendente"), [])
        novo, criado = orq.abrir_avaliacao("review00000001", "demo")  # pode ser refeito
        self.assertTrue(criado)
        self.assertNotEqual(novo["id"], caso["id"])


class VariasExecucoesSeguidas(unittest.TestCase):
    def test_dois_casos_em_sequencia_e_em_threads_reaproveitam_o_loop(self):
        from concurrent.futures import ThreadPoolExecutor
        registro = RegistroMemoria()
        orq = Orquestrador(registro, DadosFalsos())
        roteiro(*_passos_j1(J1_OK), *_passos_j1(J1_OK))
        primeiro, _ = orq.abrir_avaliacao("review00000001", "demo")
        orq.executar_avaliacao(primeiro["id"])
        registro.atualizar_caso(primeiro["id"], status="falhou")  # libera reabrir a mesma avaliação
        segundo, _ = orq.abrir_avaliacao("review00000001", "demo")
        with ThreadPoolExecutor(1) as pool:  # a API executa casos em threads de trabalho
            pool.submit(orq.executar_avaliacao, segundo["id"]).result()
        self.assertEqual(registro.obter_caso(segundo["id"])["status"], "aguardando_humano")


if __name__ == "__main__":
    unittest.main()
