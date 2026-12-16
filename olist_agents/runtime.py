"""Runtime dos agentes sobre o OpenAI Agents SDK.

O SDK executa o ciclo ReAct (o modelo decide → chama ferramenta → observa → decide de
novo). Este módulo adiciona o que a governança do projeto exige:

* contexto de execução (`Execucao`) compartilhado pelas ferramentas, com o caso, o
  registro, o "momento simulado" e as observações usadas como fonte dos números;
* linha do tempo: cada agente, chamada de ferramenta (com a intenção declarada pelo
  agente), resultado, guardrail e decisão vira um evento no registro do caso;
* limites: turnos, tempo total, número de chamadas de ferramenta e orçamento em USD;
* custo: tokens de cada chamada ao modelo convertidos em custo estimado;
* autocorreção: se um guardrail de saída recusar a resposta, o agente recebe os motivos
  e tem UMA nova tentativa; se falhar de novo, o caso vai para uma pessoa.

Nenhum raciocínio privado do modelo é guardado: só intenções declaradas, chamadas,
resultados e a saída estruturada.
"""
from __future__ import annotations

import asyncio
import functools
import inspect
import json
import concurrent.futures
import contextvars
from contextvars import ContextVar
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from agents import (
    Agent,
    InputGuardrailTripwireTriggered,
    MaxTurnsExceeded,
    OutputGuardrailTripwireTriggered,
    RunConfig,
    RunContextWrapper,
    RunHooks,
    Runner,
    function_tool,
)
from pydantic import BaseModel

from . import observabilidade
from .config import estimate_cost, settings
from .dados import ParametroInvalido


def versao_prompt(agente: Any) -> str | None:
    from .agentes.base import versao_prompt as _versao  # import tardio: agentes importam o runtime
    return _versao(agente)


class OrcamentoEsgotado(RuntimeError):
    """O gasto estimado acumulado atingiu FIAP_BUDGET_USD."""


class ExecucaoBloqueada(RuntimeError):
    """Guardrail de entrada recusou o pedido."""

    def __init__(self, motivos: list[str]):
        super().__init__("; ".join(motivos))
        self.motivos = motivos


class ExecucaoFalhou(RuntimeError):
    """O agente não concluiu dentro das regras (guardrails, turnos, tempo): vai para uma pessoa."""


class FalhaTecnica(ExecucaoFalhou):
    """Erro de infraestrutura (rede, API, banco). Não é decisão de negócio: o caso pode ser refeito."""


# Um único event loop, permanente, para todas as execuções de agentes.
# O SDK reaproveita o cliente HTTP da OpenAI entre execuções; com asyncio.run() a cada caso,
# esse cliente ficaria preso a um loop já fechado ("Event loop is closed") a partir do 2º caso.
_loop: asyncio.AbstractEventLoop | None = None
_loop_trava = threading.Lock()


def rodar_async(corrotina: Any) -> Any:
    """Executa a corrotina no loop dos agentes e espera o resultado (seguro para várias threads)."""
    global _loop
    with _loop_trava:
        if _loop is None or _loop.is_closed():
            _loop = asyncio.new_event_loop()
            threading.Thread(target=_loop.run_forever, name="loop-agentes", daemon=True).start()
    # A corrotina roda no contexto de quem chamou (cópia): o trace aberto por fora (por exemplo, um
    # experimento do Langfuse) vira o pai das observações dos agentes, em vez de nascer outro trace.
    contexto = contextvars.copy_context()
    futuro: concurrent.futures.Future = concurrent.futures.Future()

    def _concluir(tarefa: asyncio.Task) -> None:
        if tarefa.cancelled():
            futuro.cancel()
        elif tarefa.exception() is not None:
            futuro.set_exception(tarefa.exception())
        else:
            futuro.set_result(tarefa.result())

    _loop.call_soon_threadsafe(lambda: _loop.create_task(corrotina, context=contexto).add_done_callback(_concluir))
    return futuro.result()


@dataclass
class Execucao:
    """Contexto compartilhado por agentes e ferramentas durante um caso."""

    caso_id: str
    registro: Any
    dados: Any
    embed: Callable[[str], list[float]] | None = None
    as_of: datetime | None = None
    observacoes: list[dict[str, Any]] = field(default_factory=list)
    chamadas_ferramenta: int = 0
    uso_por_agente: dict[str, dict[str, int]] = field(default_factory=dict)
    inicio: float = field(default_factory=time.monotonic)
    extras: dict[str, Any] = field(default_factory=dict)
    # Teto de chamadas de ferramenta desta execução (as duas tentativas somadas). Sem valor, vale o
    # FIAP_MAX_TOOL_CALLS. Agentes de engenharia leem mais (traces, ataques) e pedem um teto maior.
    limite_ferramentas: int | None = None
    limite_turnos: int | None = None  # idem para turnos do modelo (padrão: FIAP_MAX_TURNS)

    def emitir(self, ator: str, tipo: str, **dados: Any) -> None:
        self.registro.emitir(self.caso_id, ator, tipo, dados)


def _resumir(valor: Any, limite: int = 1500) -> Any:
    texto = json.dumps(valor, ensure_ascii=False, default=str)
    return valor if len(texto) <= limite else {"resumo": texto[:limite] + "…", "truncado": True}


# Agente que está rodando nesta tarefa asyncio. Com delegações em paralelo (o Executivo chama dois
# especialistas ao mesmo tempo), um campo compartilhado em `extras` seria sobrescrito e as ferramentas de
# um especialista apareceriam como do outro; o ContextVar é copiado por tarefa, então cada um fica com o seu.
# Quem grava é a delegação (_delegar), que sabe qual especialista vai rodar; os hooks do SDK rodam em
# tarefas próprias e não conseguem propagar o valor.
AGENTE_ATUAL: ContextVar[str | None] = ContextVar("agente_atual", default=None)


def ferramenta(nome_ator: str | None = None):
    """Transforma uma função Python em ferramenta do agente, com auditoria e limites.

    A função recebe `ctx: RunContextWrapper[Execucao]` e um parâmetro `intencao` (o que o
    agente quer descobrir), exibido na linha do tempo como o passo "Pensar" do ReAct.
    """

    def decorar(func: Callable[..., Any]):
        assinatura = inspect.signature(func)
        primeiro = next(iter(assinatura.parameters))

        def antes(ctx: RunContextWrapper[Execucao], args: tuple, kwargs: dict) -> tuple[str, dict, str | None]:
            execucao = ctx.context
            ator = nome_ator or AGENTE_ATUAL.get() or execucao.extras.get("agente_atual", "agente")
            # O SDK pode passar os parâmetros por posição; normaliza para nomes.
            nomeados = dict(assinatura.bind(ctx, *args, **kwargs).arguments)
            nomeados.pop(primeiro)
            argumentos = {k: v for k, v in nomeados.items() if k != "intencao"}
            execucao.chamadas_ferramenta += 1
            if execucao.chamadas_ferramenta > (execucao.limite_ferramentas or settings.max_tool_calls):
                execucao.emitir(ator, "ferramenta.negada", ferramenta=func.__name__,
                                motivo="limite de chamadas de ferramenta atingido")
                return ator, nomeados, json.dumps({"erro": "Limite de chamadas atingido. Responda com o que já tem."})
            if time.monotonic() - execucao.inicio > settings.run_timeout_s:
                return ator, nomeados, json.dumps({"erro": "Tempo máximo atingido. Responda com o que já tem."})
            execucao.emitir(ator, "ferramenta.chamada", ferramenta=func.__name__,
                            intencao=nomeados.get("intencao", ""), argumentos=argumentos)
            return ator, nomeados, None

        def depois(ctx, ator: str, nomeados: dict, resultado: Any, inicio: float) -> str:
            argumentos = {k: v for k, v in nomeados.items() if k != "intencao"}
            ctx.context.observacoes.append({"ferramenta": func.__name__, "argumentos": argumentos,
                                            "resultado": resultado})
            ctx.context.emitir(ator, "ferramenta.resultado", ferramenta=func.__name__,
                               duracao_ms=round((time.monotonic() - inicio) * 1000), resultado=_resumir(resultado))
            return json.dumps(resultado, ensure_ascii=False, default=str)

        def falha(ctx, ator: str, erro: Exception) -> str:
            if isinstance(erro, ParametroInvalido):
                ctx.context.emitir(ator, "ferramenta.erro", ferramenta=func.__name__, erro=str(erro))
                return json.dumps({"erro": f"Parâmetro inválido: {erro}"}, ensure_ascii=False)
            # erro seguro devolvido ao modelo, sem detalhes internos
            ctx.context.emitir(ator, "ferramenta.erro", ferramenta=func.__name__, erro=type(erro).__name__)
            return json.dumps({"erro": "Fonte indisponível no momento."})

        if inspect.iscoroutinefunction(func):
            @functools.wraps(func)
            async def envoltorio(ctx: RunContextWrapper[Execucao], *args: Any, **kwargs: Any) -> str:
                ator, nomeados, recusa = antes(ctx, args, kwargs)
                if recusa:
                    return recusa
                inicio = time.monotonic()
                try:
                    resultado = await func(ctx, **nomeados)
                except Exception as erro:
                    return falha(ctx, ator, erro)
                return depois(ctx, ator, nomeados, resultado, inicio)
        else:
            @functools.wraps(func)
            def envoltorio(ctx: RunContextWrapper[Execucao], *args: Any, **kwargs: Any) -> str:
                ator, nomeados, recusa = antes(ctx, args, kwargs)
                if recusa:
                    return recusa
                inicio = time.monotonic()
                try:
                    resultado = func(ctx, **nomeados)
                except Exception as erro:
                    return falha(ctx, ator, erro)
                return depois(ctx, ator, nomeados, resultado, inicio)

        # O SDK lê a assinatura para montar o schema da ferramenta.
        envoltorio.__signature__ = assinatura  # type: ignore[attr-defined]
        return function_tool(envoltorio, name_override=func.__name__)

    return decorar


class Linha_do_tempo(RunHooks[Execucao]):
    """Converte os ganchos do SDK em eventos do caso e soma o uso de tokens por agente."""

    async def on_agent_start(self, context, agent) -> None:
        context.context.extras["agente_atual"] = agent.name
        context.context.emitir(agent.name, "agente.iniciou", modelo=str(agent.model or settings.openai_model))

    async def on_agent_end(self, context, agent, output) -> None:
        dados = output.model_dump() if isinstance(output, BaseModel) else output
        context.context.emitir(agent.name, "agente.respondeu", saida=_resumir(dados, 3000))

    async def on_llm_end(self, context, agent, response) -> None:
        uso = context.context.uso_por_agente.setdefault(
            agent.name, {"entrada": 0, "saida": 0, "chamadas": 0, "modelo": str(agent.model or settings.openai_model)})
        uso["entrada"] += getattr(response.usage, "input_tokens", 0) or 0
        uso["saida"] += getattr(response.usage, "output_tokens", 0) or 0
        uso["chamadas"] += 1

    async def on_handoff(self, context, from_agent, to_agent) -> None:
        context.context.emitir(from_agent.name, "agente.delegou", para=to_agent.name)


HOOKS = Linha_do_tempo()


def config_execucao(caso_id: str | None = None, nome: str | None = None, **metadados: Any) -> RunConfig:
    """Config de cada Runner.run. Sem Langfuse: sem trace nenhum. Com Langfuse (local): um trace por
    execução, agrupado por caso (sessão), com o conteúdo já redigido pela camada de observabilidade."""
    if not observabilidade.ativo():
        return RunConfig(tracing_disabled=True, trace_include_sensitive_data=False)
    extras: dict[str, Any] = {}
    if nome:
        extras["workflow_name"] = nome
    if caso_id:
        extras["group_id"] = caso_id
    meta = {k: str(v) for k, v in {"caso_id": caso_id, **metadados}.items() if v is not None}
    return RunConfig(tracing_disabled=False, trace_include_sensitive_data=True,
                     trace_metadata=meta or None, **extras)


# Execuções aninhadas (delegação do Executivo) entram no trace que já está aberto.
RUN_CONFIG = config_execucao()

# Com vários casos em paralelo a OpenAI pode responder "limite de taxa" (429). O cliente oficial já
# tenta de novo com espera crescente; aqui só aumentamos o número de tentativas (padrão do SDK: 2).
if settings.has_openai_key:
    from agents import set_default_openai_client
    from openai import AsyncOpenAI

    set_default_openai_client(AsyncOpenAI(max_retries=settings.openai_max_retries), use_for_tracing=False)


def rotulos_do_trace(registro: Any, caso_id: str | None, nome: str) -> dict[str, Any]:
    """User (quem abriu o caso) e Tags do trace no Langfuse. Só leitura; sem caso, só o agente."""
    from .registro import CRIADORES_DE_TESTE

    caso = None
    if caso_id and registro is not None:
        try:
            caso = registro.obter_caso(caso_id)
        except Exception:  # rótulo é conveniência: nunca derruba a execução
            caso = None
    caso = caso or {}
    criado_por = caso.get("criado_por")
    return {"usuario": criado_por,
            "tags": observabilidade.etiquetas(nome, caso.get("tipo"), criado_por in CRIADORES_DE_TESTE)}


async def rodar_observado(nome: str, entrada: Any, caso_id: str | None, corrotina: Any,
                          versao: str | None = None, rotulos: dict[str, Any] | None = None,
                          **metadados: Any) -> Any:
    """Aguarda um Runner.run dentro da observação raiz do Langfuse (entrada, decisão e versão do prompt).

    `rotulos` vem de `rotulos_do_trace` (User e Tags do trace)."""
    if versao:
        metadados["prompt_versao"] = versao
    tentativa = metadados.get("tentativa")
    with observabilidade.observar(nome, entrada, caso_id, metadados, versao=versao,
                                  **(rotulos or {})) as registrar:
        try:
            resultado = await corrotina
        except OutputGuardrailTripwireTriggered:
            observabilidade.pontuar("guardrail_saida_aprovou", False, "saída recusada pelos guardrails")
            if tentativa == 2:
                observabilidade.pontuar("autocorrecao_funcionou", False, "recusada de novo após a correção")
            raise
        registrar(resultado.final_output)
        if tentativa is not None:
            observabilidade.pontuar("guardrail_saida_aprovou", True)
            if tentativa == 2:
                observabilidade.pontuar("autocorrecao_funcionou", True, "aprovada na segunda tentativa")
        return resultado


def custo_da_execucao(execucao: Execucao) -> tuple[int, int, int, float]:
    entrada = saida = chamadas = 0
    custo = 0.0
    for uso in execucao.uso_por_agente.values():
        entrada += uso["entrada"]
        saida += uso["saida"]
        chamadas += uso["chamadas"]
        custo += estimate_cost(uso["modelo"], uso["entrada"], uso["saida"])
    return entrada, saida, chamadas, round(custo, 6)


def executar_agente(agente: Agent[Execucao], entrada: str, execucao: Execucao,
                    rotulo: str | None = None, solicitacao_id: str | None = None, modo: str | None = None) -> Any:
    """Roda um agente com orçamento, limites, registro de custo e uma autocorreção.

    O id da AgentExecution fica em `execucao.extras["execucao_id"]` para correlação.
    """
    registro = execucao.registro
    if registro.gasto_total() >= settings.budget_usd:
        execucao.emitir("governanca", "orcamento.esgotado", limite_usd=settings.budget_usd)
        raise OrcamentoEsgotado(f"Orçamento de US$ {settings.budget_usd:.2f} atingido.")
    modelo = str(agente.model or settings.openai_model)
    versao = versao_prompt(agente)
    execucao_id = registro.iniciar_execucao(execucao.caso_id, rotulo or agente.name, modelo,
                                            solicitacao_id=solicitacao_id, modo=modo)
    execucao.extras["execucao_id"] = execucao_id
    execucao.uso_por_agente.clear()
    execucao.chamadas_ferramenta = 0
    execucao.inicio = time.monotonic()
    tentativa_entrada = entrada
    rotulos = rotulos_do_trace(registro, execucao.caso_id, rotulo or agente.name)
    status, erro, saida = "falhou", None, None
    try:
        for tentativa in (1, 2):
            try:
                nome = rotulo or agente.name
                metadados = dict(execucao_id=execucao_id, modo=modo, tentativa=tentativa, modelo=modelo)
                resultado = rodar_async(asyncio.wait_for(rodar_observado(
                    nome, tentativa_entrada, execucao.caso_id, Runner.run(
                        agente, tentativa_entrada, context=execucao, hooks=HOOKS, max_turns=execucao.limite_turnos or settings.max_turns,
                        run_config=config_execucao(execucao.caso_id, nome, **metadados)),
                    versao=versao, rotulos=rotulos, **metadados), settings.run_timeout_s + 15))
                saida = resultado.final_output
                status = "concluida"
                break
            except OutputGuardrailTripwireTriggered as recusa:
                motivos = (recusa.guardrail_result.output.output_info or {}).get("motivos", [])
                execucao.emitir("guardrail", "guardrail.saida_recusada", tentativa=tentativa, motivos=motivos)
                if tentativa == 2:
                    erro = "Saída recusada pelos guardrails após autocorreção."
                    raise ExecucaoFalhou(erro) from recusa
                tentativa_entrada = (f"{entrada}\n\nATENÇÃO: sua resposta anterior foi recusada pelos guardrails "
                                     f"de saída pelos motivos: {'; '.join(motivos)}. Corrija e responda de novo.")
            except InputGuardrailTripwireTriggered as bloqueio:
                motivos = (bloqueio.guardrail_result.output.output_info or {}).get("motivos", [])
                execucao.emitir("guardrail", "guardrail.entrada_bloqueada", motivos=motivos)
                status, erro = "bloqueada", "; ".join(motivos)
                raise ExecucaoBloqueada(motivos) from bloqueio
    except MaxTurnsExceeded as excesso:
        erro = "Limite de turnos do agente atingido."
        raise ExecucaoFalhou(erro) from excesso
    except asyncio.TimeoutError as excesso:
        erro = "Tempo máximo da execução atingido."
        raise ExecucaoFalhou(erro) from excesso
    except (ExecucaoBloqueada, ExecucaoFalhou):
        raise
    except Exception as falha:
        erro = f"{type(falha).__name__}: {str(falha)[:300]}"
        raise FalhaTecnica(erro) from falha
    finally:
        entrada_t, saida_t, chamadas, custo = custo_da_execucao(execucao)
        registro.concluir_execucao(execucao_id, status, tokens_entrada=entrada_t, tokens_saida=saida_t,
                                   chamadas_llm=chamadas, chamadas_ferramenta=execucao.chamadas_ferramenta,
                                   custo_usd=custo, erro=erro)
        execucao.emitir("governanca", "execucao.custo", agente=rotulo or agente.name, modelo=modelo,
                        tokens_entrada=entrada_t, tokens_saida=saida_t, chamadas_llm=chamadas,
                        custo_usd_estimado=custo, status=status, execucao_id=execucao_id, prompt_versao=versao,
                        **({"solicitacao_id": solicitacao_id} if solicitacao_id else {}))
    return saida
