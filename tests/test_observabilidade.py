"""Langfuse: só liga com endereço local e redige dados pessoais antes de exportar."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from olist_agents import observabilidade as obs
from olist_agents.runtime import config_execucao

CHAVES = {"LANGFUSE_PUBLIC_KEY": "pk-lf-x", "LANGFUSE_SECRET_KEY": "sk-lf-x", "FIAP_LANGFUSE": "1"}


class TestConfiguracao(unittest.TestCase):
    def test_desligado_nos_testes(self):
        self.assertFalse(obs.ativo())
        self.assertTrue(config_execucao("caso-1", "J1").tracing_disabled)

    def test_sem_chaves_nao_liga(self):
        with patch.dict(os.environ, {"FIAP_LANGFUSE": "1", "LANGFUSE_PUBLIC_KEY": "", "LANGFUSE_SECRET_KEY": "",
                                     "LANGFUSE_BASE_URL": ""}):
            pode, motivo = obs.configuracao()
        self.assertFalse(pode)
        self.assertIn("LANGFUSE_PUBLIC_KEY", motivo)

    def test_endereco_remoto_e_recusado(self):
        for url in ("https://cloud.langfuse.com", "https://us.cloud.langfuse.com", "http://10.0.0.5:3000"):
            with patch.dict(os.environ, {**CHAVES, "LANGFUSE_BASE_URL": url}):
                pode, _ = obs.configuracao()
            self.assertFalse(pode, url)

    def test_endereco_local_e_aceito(self):
        for url in ("http://localhost:3000", "http://127.0.0.1:3000", "http://langfuse-web:3000"):
            with patch.dict(os.environ, {**CHAVES, "LANGFUSE_BASE_URL": url}):
                pode, _ = obs.configuracao()
            self.assertTrue(pode, url)

    def test_chave_de_desligar(self):
        with patch.dict(os.environ, {**CHAVES, "LANGFUSE_BASE_URL": "http://localhost:3000", "FIAP_LANGFUSE": "0"}):
            pode, _ = obs.configuracao()
        self.assertFalse(pode)


class TestMascara(unittest.TestCase):
    def test_redige_dado_pessoal_nos_spans(self):
        spans = {
            "a": SimpleNamespace(attributes={"input.value": "meu email é ana@exemplo.com", "n": 3}),
            "b": SimpleNamespace(attributes={"output.value": "pedido entregue"}),
            "c": SimpleNamespace(attributes={"llm.input_messages": ("cpf 123.456.789-09", "ok")}),
            "d": SimpleNamespace(attributes={"llm.invocation_parameters": '{"created_at": 1765799365.0}'}),
        }
        resultado = obs.mascarar_spans(params=SimpleNamespace(spans=spans))
        patches = resultado.span_patches
        self.assertNotIn("b", patches)
        texto = patches["a"].set_attributes["input.value"]
        self.assertNotIn("ana@exemplo.com", texto)
        self.assertIn("[EMAIL]", texto)
        self.assertTrue(patches["a"].set_attributes["lgpd.redigido"])
        self.assertNotIn("123.456.789-09", " ".join(patches["c"].set_attributes["llm.input_messages"]))
        self.assertNotIn("d", patches)  # atributo técnico: o timestamp não vira [TELEFONE]

    def test_timestamp_no_conteudo_nao_vira_telefone(self):
        texto = '{"created_at": 1765799365.0, "texto": "me liga no (11) 98765-4321"}'
        span = SimpleNamespace(attributes={"output.value": texto})
        novo = obs.mascarar_spans(params=SimpleNamespace(spans={"x": span})).span_patches["x"].set_attributes
        self.assertIn('"created_at": 1765799365.0', novo["output.value"])
        self.assertNotIn("98765-4321", novo["output.value"])

    def test_versao_do_prompt_muda_com_as_instrucoes(self):
        from agents import Agent
        from olist_agents.agentes.base import versao_prompt
        a, b = Agent(name="x", instructions="prompt A"), Agent(name="x", instructions="prompt A")
        c = Agent(name="x", instructions="prompt A com uma vírgula,")
        self.assertEqual(versao_prompt(a), versao_prompt(b))
        self.assertNotEqual(versao_prompt(a), versao_prompt(c))
        self.assertEqual(len(versao_prompt(a)), 8)
        self.assertIsNone(versao_prompt(Agent(name="x", instructions=lambda ctx, ag: "dinâmico")))

    def test_pontuar_desligado_nao_faz_nada(self):
        from olist_agents import observabilidade
        observabilidade.pontuar("guardrail_saida_aprovou", True)  # sem Langfuse: não levanta erro

    def test_rodar_async_leva_o_contexto_de_quem_chamou(self):
        # é o que pendura os agentes no trace do experimento, em vez de abrir outro trace
        import contextvars
        from olist_agents.runtime import rodar_async
        marca = contextvars.ContextVar("marca", default="vazio")
        marca.set("experimento")

        async def ler():
            return marca.get()
        self.assertEqual(rodar_async(ler()), "experimento")

    def test_observar_desligado_nao_faz_nada(self):
        with obs.observar("J1", "entrada", "caso-1") as registrar:
            registrar({"caminho": "encaminhar_humano"})


if __name__ == "__main__":
    unittest.main()


class EtiquetasDoTrace(unittest.TestCase):
    def test_etiquetas_dizem_quem_rodou_e_de_onde_veio(self):
        from olist_agents.observabilidade import etiquetas
        self.assertEqual(etiquetas("Agente de QA · revisão", "engenharia"),
                         ["agente:qa", "area:engenharia", "etapa:revisao", "caso:engenharia", "origem:real"])
        self.assertEqual(etiquetas("Agente Logístico · L3", "pedido", de_teste=True),
                         ["agente:logistico", "area:operacao", "etapa:l3", "caso:pedido", "origem:experimento"])
        self.assertEqual(etiquetas("Guardrail de escopo"), ["agente:guardrail", "area:governanca", "origem:real"])

    def test_rotulos_do_trace_usam_quem_abriu_o_caso(self):
        from olist_agents.registro import RegistroMemoria
        from olist_agents.runtime import rotulos_do_trace
        registro = RegistroMemoria()
        caso = registro.criar_caso("avaliacao", "t", "avaliacao-automatica")
        rotulos = rotulos_do_trace(registro, caso["id"], "Agente da Jornada do Cliente · J1")
        self.assertEqual(rotulos["usuario"], "avaliacao-automatica")
        self.assertIn("origem:experimento", rotulos["tags"])
        self.assertEqual(rotulos_do_trace(registro, "caso-inexistente", "Agente de QA · revisão")["usuario"], None)
