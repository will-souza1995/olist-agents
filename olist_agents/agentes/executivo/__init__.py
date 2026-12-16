"""Agente Executivo (Orquestrador) — E0 (triagem e delegação de todo caso novo), E3 (avaliação do
retorno do especialista), E2 (pergunta da diretoria) e E1 (resumo dos casos).

O Executivo não lê dados brutos: suas ferramentas são os próprios agentes especializados
("agents as tools"). Cada delegação roda o especialista com o mesmo contexto do caso, então
as chamadas dele também entram na linha do tempo e nas fontes conferidas pelos guardrails.
(Sem `from __future__ import annotations`: o SDK lê as anotações das ferramentas.)
"""
from agents import OutputGuardrailTripwireTriggered, RunContextWrapper, Runner

from ... import ferramentas as f
from ...guardrails import (guardrail_avaliacao_executiva, guardrail_entrada_executivo, guardrail_numeros,
                           guardrail_triagem)
from ...runtime import (AGENTE_ATUAL, HOOKS, RUN_CONFIG, Execucao, ferramenta, rodar_observado, rotulos_do_trace,
                        versao_prompt)
from .. import jornada, logistico
from ..base import criar
from ..schemas import SaidaAvaliacaoExecutiva, SaidaExecutivo, SaidaResumo, SaidaTriagem

NOME = "Agente Executivo"


async def _delegar(ctx: RunContextWrapper[Execucao], especialista, pergunta: str) -> dict:
    execucao = ctx.context
    anterior = AGENTE_ATUAL.get() or execucao.extras.get("agente_atual")
    marca = AGENTE_ATUAL.set(especialista.name)  # nesta tarefa, as ferramentas são do especialista
    execucao.emitir(anterior or NOME, "agente.delegou", para=especialista.name, pergunta=pergunta)
    try:
        # o especialista ganha a própria observação no trace do Executivo: entrada, saída e versão do prompt
        resultado = await rodar_observado(
            especialista.name, pergunta, execucao.caso_id,
            Runner.run(especialista, pergunta, context=execucao, hooks=HOOKS, max_turns=8, run_config=RUN_CONFIG),
            versao=versao_prompt(especialista), delegado_por=anterior or NOME,
            rotulos=rotulos_do_trace(execucao.registro, execucao.caso_id, especialista.name))
        return resultado.final_output.model_dump()
    except OutputGuardrailTripwireTriggered as recusa:
        motivos = (recusa.guardrail_result.output.output_info or {}).get("motivos", [])
        execucao.emitir("guardrail", "guardrail.saida_recusada", agente=especialista.name, motivos=motivos)
        return {"erro": "A resposta do especialista foi recusada pelos guardrails.", "motivos": motivos,
                "orientacao": "Reformule a pergunta de forma mais específica ou siga sem este dado."}
    finally:
        execucao.extras["agente_atual"] = anterior
        AGENTE_ATUAL.reset(marca)


@ferramenta()
async def consultar_agente_logistico(ctx: RunContextWrapper[Execucao], intencao: str, pergunta: str) -> dict:
    """Delega uma pergunta ao Agente Logístico (atraso, origem seller × transporte, rotas, UFs, categorias).

    Args:
        intencao: em uma frase, por que você está delegando esta pergunta.
        pergunta: pergunta específica e autocontida, com UF/período quando houver.
    """
    return await _delegar(ctx, logistico.analista(), pergunta)


@ferramenta()
async def consultar_agente_jornada(ctx: RunContextWrapper[Execucao], intencao: str, pergunta: str) -> dict:
    """Delega uma pergunta ao Agente da Jornada do Cliente (notas, avaliações negativas, motivos nos comentários).

    Args:
        intencao: em uma frase, por que você está delegando esta pergunta.
        pergunta: pergunta específica e autocontida, com UF/período quando houver.
    """
    return await _delegar(ctx, jornada.analista(), pergunta)


def agente_e2():
    return criar(f"{NOME} · E2", "executivo", "e2_pergunta",
                 [consultar_agente_logistico, consultar_agente_jornada], SaidaExecutivo,
                 guardrails_saida=[guardrail_numeros], guardrails_entrada=[guardrail_entrada_executivo])


def agente_e1():
    return criar(f"{NOME} · E1", "executivo", "e1_resumo",
                 [f.resumo_do_registro_de_casos, consultar_agente_logistico, consultar_agente_jornada],
                 SaidaResumo, guardrails_saida=[guardrail_numeros])


def agente_e0():
    """Triagem: porta de entrada de todo caso novo. Decide natureza, prioridade e especialista."""
    return criar(f"{NOME} · E0", "executivo", "e0_triagem",
                 [f.ler_caso_recebido, f.competencias_dos_especialistas], SaidaTriagem,
                 guardrails_saida=[guardrail_triagem])


def agente_e3():
    """Avaliação do retorno: decide resolver, delegar de novo, encaminhar a uma pessoa ou encerrar."""
    return criar(f"{NOME} · E3", "executivo", "e3_avaliacao",
                 [f.ler_respostas_dos_especialistas, f.ler_caso_recebido, f.competencias_dos_especialistas],
                 SaidaAvaliacaoExecutiva, guardrails_saida=[guardrail_avaliacao_executiva])
