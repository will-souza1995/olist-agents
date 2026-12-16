"""Agente de Dev, modo prompt: edição só de acréscimo, comparação com a linha de base (sem custo)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.apoio import chamar, responder, roteiro

from olist_agents import desenvolvimento_prompt as dp
from olist_agents.agentes.schemas import PropostaPrompt
from olist_agents.dados import ParametroInvalido
from olist_agents.registro import RegistroMemoria

PROMPT = (dp.RAIZ / dp.PROMPT_J1).read_text(encoding="utf-8")
ANTIGO = "**Se faltar informação:**"
NOVO = "**Antes de responder:** se a resposta fala em encaminhar, o caminho é encaminhar_humano.\n\n" + ANTIGO


def item(recusas=0, erro=None, caminho="resposta_simples", caso="c"):
    return {"caso_id": caso, "status": "concluido", "erro": erro, "caminho": caminho, "custo_usd": 0.005,
            "recusas_guardrail": recusas}


BASE = {"prompt_versao": "x", "rodada": "base",
        "itens": {"r1": item(1), "r2": item(2, "ExecucaoFalhou"), "r3": item(), "r4": item(caminho="encaminhar_humano")}}


class EdicaoSoDeAcrescimo(unittest.TestCase):
    def test_acrescimo_valido(self):
        self.assertIn("Antes de responder", dp.editar(PROMPT, ANTIGO, NOVO))

    def test_apagar_instrucao_e_recusado(self):
        with self.assertRaises(ParametroInvalido):
            dp.editar(PROMPT, ANTIGO, "**Se faltar:**")

    def test_trecho_inexistente_e_recusado(self):
        with self.assertRaises(ParametroInvalido):
            dp.editar(PROMPT, "não existe no prompt", "não existe no prompt e mais")

    def test_acrescimo_grande_demais(self):
        with self.assertRaises(ParametroInvalido):
            dp.editar(PROMPT, ANTIGO, "x" * 1000 + ANTIGO)

    def test_guardrail_exige_edicao_simulada(self):
        proposta = PropostaPrompt(resumo="r", recusa_alvo="a", trecho_antigo=ANTIGO, trecho_novo=NOVO,
                                  justificativa="j", limitacoes="l")
        self.assertTrue(dp.validar_proposta_prompt(proposta, []))
        self.assertEqual(dp.validar_proposta_prompt(proposta, [(ANTIGO, NOVO)]), [])


class Comparacao(unittest.TestCase):
    def test_amostra_pega_todas_as_recusas_e_algumas_sem(self):
        self.assertEqual(dp.amostra(BASE), ["r1", "r2", "r3", "r4"])

    def test_melhora_com_menos_recusas_sem_falha_nova(self):
        nova = {"r1": item(), "r2": item(), "r3": item(), "r4": item(caminho="encaminhar_humano")}
        c = dp.comparar(BASE["itens"], nova, ["r1", "r2", "r3", "r4"])
        self.assertTrue(c["melhorou"])
        self.assertEqual((c["antes"]["com_recusa"], c["depois"]["com_recusa"]), (2, 0))

    def test_falha_nova_reprova_mesmo_com_menos_recusas(self):
        nova = {"r1": item(), "r2": item(1, "ExecucaoFalhou"), "r3": item(erro="ExecucaoFalhou"), "r4": item()}
        c = dp.comparar(BASE["itens"], nova, ["r1", "r2", "r3", "r4"])
        self.assertFalse(c["melhorou"])
        self.assertEqual(c["caminho_mudou"], ["r4"])


class FluxoDoModoPrompt(unittest.TestCase):
    def test_proposta_medida_e_registrada(self):
        from olist_agents.agentes.base import versao_prompt
        from olist_agents.agentes.jornada import agente_j1
        registro = RegistroMemoria()
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        base = dict(BASE, prompt_versao=versao_prompt(agente_j1()))
        entrega = {"branch": "dev/p", "passou": True, "verificacao": "ok", "link_pr": "u"}
        final = {"resumo": "Conferência final", "recusa_alvo": "promete encaminhar", "trecho_antigo": ANTIGO,
                 "trecho_novo": NOVO, "justificativa": "j", "limitacoes": "l"}
        roteiro([chamar("ler_prompt_j1", {"intencao": "ver o prompt"}, 1)],
                [chamar("simular_edicao", {"intencao": "conferir", "trecho_antigo": ANTIGO, "trecho_novo": NOVO}, 2)],
                [responder(final)])
        with patch.object(dp, "linha_de_base", lambda: base), patch.object(dp, "PROPOSTAS", Path(pasta.name)), \
                patch.object(dp, "medir_e_entregar", lambda p, r, e: entrega):
            _resultado, arquivo = dp.corrigir_prompt(registro, "teste", enviar=True)
        salvo = json.loads(arquivo.read_text(encoding="utf-8"))
        self.assertEqual(salvo["avaliacoes"], ["r1", "r2", "r3", "r4"])
        self.assertEqual(registro.obter_caso(salvo["caso_id"])["etapa"], "aguardando_revisao_do_pr")

    def test_linha_de_base_de_outro_prompt_e_recusada(self):
        with patch.object(dp, "linha_de_base", lambda: BASE):
            with self.assertRaises(ParametroInvalido):
                dp.corrigir_prompt(RegistroMemoria(), "teste")


class AmostraFixa(unittest.TestCase):
    def test_amostra_gravada_na_linha_de_base_vale(self):
        self.assertEqual(dp.amostra(dict(BASE, amostra=["r3", "r1"])), ["r3", "r1"])
