"""Antes e depois de uma mudança de prompt: o painel lê os eventos do registro e classifica o efeito."""
import unittest

from olist_agents.painel_engenharia import _efeito, _execucao_j1


def ev(tipo, **dados):
    return {"tipo": tipo, "dados": dados}


AVALIACAO = ev("ferramenta.resultado", ferramenta="ler_avaliacao",
               resultado={"nota": 2, "comentario_do_cliente": "<<<veio sem embalagem>>>"})


class AntesEDepois(unittest.TestCase):
    def test_rascunho_recusado_que_vai_para_pessoa(self):
        x = _execucao_j1([AVALIACAO,
                          ev("agente.respondeu", saida={"resposta_cliente": "Vamos encaminhar ao seller.", "caminho": "resposta_simples"}),
                          ev("guardrail.saida_recusada", motivos=["promessa de encaminhamento"]),
                          ev("agente.respondeu", saida={"resposta_cliente": "Vamos encaminhar.", "caminho": "resposta_simples"}),
                          ev("guardrail.saida_recusada", motivos=["promessa de encaminhamento"])], "aguardando_humano")
        self.assertEqual((x["comentario"], x["nota"], x["recusas"], x["desfecho"]), ("veio sem embalagem", 2, 2, "pessoa"))
        self.assertEqual(x["primeiro_rascunho"], "Vamos encaminhar ao seller.")
        self.assertIsNone(x["resposta"])  # nada foi enviado ao cliente

    def test_efeitos(self):
        pessoa_recusa = {"desfecho": "pessoa", "recusas": 2}
        pessoa = {"desfecho": "pessoa", "recusas": 0}
        enviada = {"desfecho": "enviada", "recusas": 0}
        self.assertEqual(_efeito(pessoa_recusa, enviada), "alvo")
        self.assertEqual(_efeito(pessoa, enviada), "mais_autonomia")
        self.assertEqual(_efeito(enviada, pessoa), "mais_cautela")
        self.assertEqual(_efeito(enviada, enviada), "outro")


if __name__ == "__main__":
    unittest.main()
