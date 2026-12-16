"""Agente de QA: leitura do Langfuse local, ferramentas, guardrail e fluxo da revisão.

O QA só lê (traces, notas e casos de teste) e propõe. As propostas vão para evals/propostas/ e só
entram nos datasets com `python evals/qa.py aprovar` — decisão de uma pessoa, registrada no caso.
"""
from __future__ import annotations

import base64
import csv
import json
import os
import re
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from agents import Agent, GuardrailFunctionOutput, RunContextWrapper, output_guardrail

from . import observabilidade
from .dados import ParametroInvalido
from .pii import contem_dado_pessoal, redigir
from .runtime import Execucao, executar_agente, ferramenta

RAIZ = Path(__file__).resolve().parents[1]
EVALS = RAIZ / "evals"
PROPOSTAS = EVALS / "propostas"
ATOR = "Agente de QA"
LIMITE_FERRAMENTAS = 35
NOTAS_DE_PROBLEMA = {  # nota → valor que indica problema
    "guardrail_saida_aprovou": 0, "autocorrecao_funcionou": 0, "concluiu_sem_erro": 0,
    "guardrail_recusou": 1, "para_pessoa": 1, "guardrail_acertou": 0,
}
_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_REVIEW = re.compile(r"^[0-9a-f]{32}$")
Ctx = RunContextWrapper[Execucao]


# ---- leitura do Langfuse (só local, só leitura) ----------------------------------------
class LeitorLangfuse:
    def __init__(self) -> None:
        ok, motivo = observabilidade.configuracao()
        if not ok:
            raise ParametroInvalido(f"Langfuse indisponível: {motivo}")
        self.base = os.environ["LANGFUSE_BASE_URL"].rstrip("/")
        chave = f"{os.environ['LANGFUSE_PUBLIC_KEY']}:{os.environ['LANGFUSE_SECRET_KEY']}"
        self._auth = "Basic " + base64.b64encode(chave.encode()).decode()

    def _get(self, caminho: str, **params: Any) -> dict[str, Any]:
        url = f"{self.base}{caminho}?{urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})}"
        pedido = urllib.request.Request(url, headers={"Authorization": self._auth})
        with urllib.request.urlopen(pedido, timeout=20) as resposta:
            return json.load(resposta)

    def notas(self, limite: int = 500) -> list[dict[str, Any]]:
        dados, cursor = [], None
        while len(dados) < limite:
            pagina = self._get("/api/public/v3/scores", limit=100, fields="core,subject", cursor=cursor)
            dados += pagina.get("data", [])
            cursor = (pagina.get("meta") or {}).get("cursor")
            if not cursor or not pagina.get("data"):
                break
        return dados[:limite]

    def observacoes(self, trace_id: str) -> list[dict[str, Any]]:
        return self._get("/api/public/v2/observations", traceId=trace_id, limit=100,
                         fields="core,basic,io,metadata,usage").get("data", [])


_leitor: LeitorLangfuse | None = None


def leitor() -> LeitorLangfuse:
    global _leitor
    if _leitor is None:
        _leitor = LeitorLangfuse()
    return _leitor


def _texto(valor: Any, limite: int = 900) -> str:
    texto = valor if isinstance(valor, str) else json.dumps(valor, ensure_ascii=False, default=str)
    return redigir(texto[:limite]).texto


def _trace_da_nota(nota: dict[str, Any]) -> str | None:
    """Trace da nota: o próprio sujeito (kind "trace") ou o trace da observação (notas de experimento)."""
    sujeito = nota.get("subject") or {}
    if sujeito.get("kind") == "trace":
        return sujeito.get("id")
    return sujeito.get("traceId") if sujeito.get("kind") == "observation" else None


# ---- ferramentas -----------------------------------------------------------------------
@ferramenta(ATOR)
def panorama_das_notas(ctx: Ctx, intencao: str) -> dict[str, Any]:
    """Resumo das notas (scores) do Langfuse: quantidade e média de cada uma, por ambiente.

    Args:
        intencao: em uma frase, o que você quer descobrir com esta consulta.
    """
    grupos: dict[tuple[str, str], list[float]] = defaultdict(list)
    for nota in leitor().notas():
        if isinstance(nota.get("value"), (int, float, bool)):
            grupos[(nota["name"], nota.get("environment", "?"))].append(float(nota["value"]))
    return {"notas": [{"nota": n, "ambiente": amb, "quantidade": len(v), "media": round(sum(v) / len(v), 4)}
                      for (n, amb), v in sorted(grupos.items())],
            "como_ler": "BOOLEAN: média = taxa de verdadeiro. custo_usd e latencia_s: média por caso. "
                        "Ambiente sdk-experiment = rodadas de avaliação; local = operação. "
                        "guardrail_saida_aprovou = 0 significa que o guardrail PEGOU uma saída ruim (funcionou); "
                        "falha de verdade é autocorrecao_funcionou = 0 ou concluiu_sem_erro = 0. "
                        "para_pessoa = 1 é o desenho do sistema (decisão com consequência), não erro por si só."}


@ferramenta(ATOR)
def execucoes_com_problema(ctx: Ctx, intencao: str, limite: int = 10) -> dict[str, Any]:
    """Traces com nota de problema: guardrail recusou, autocorreção falhou, erro ou caso para pessoa.

    Args:
        intencao: em uma frase, o que você quer descobrir com esta consulta.
        limite: quantos traces devolver (1 a 20).
    """
    if not 1 <= limite <= 20:
        raise ParametroInvalido("limite deve ficar entre 1 e 20")
    por_trace: dict[str, list[str]] = defaultdict(list)
    for nota in leitor().notas():
        trace = _trace_da_nota(nota)
        esperado = NOTAS_DE_PROBLEMA.get(nota["name"])
        if trace and esperado is not None and float(nota.get("value") or 0) == esperado:
            por_trace[trace].append(nota["name"])
    itens = [{"trace_id": t, "problemas": sorted(set(p))} for t, p in list(por_trace.items())[:limite]]
    return {"total_com_problema": len(por_trace), "traces": itens,
            "atencao": "são sinais para investigar, não falhas confirmadas: leia o trace antes de concluir"}


@ferramenta(ATOR)
def ler_trace(ctx: Ctx, intencao: str, trace_id: str) -> dict[str, Any]:
    """Lê um trace: agentes envolvidos, entrada e saída (dados pessoais redigidos), versão do prompt,
    erros, custo e notas recebidas.

    Args:
        intencao: em uma frase, o que você quer descobrir com esta consulta.
        trace_id: identificador do trace (veio de execucoes_com_problema).
    """
    if not re.fullmatch(r"[0-9a-f]{32}", trace_id or ""):
        raise ParametroInvalido("trace_id deve ter 32 caracteres hexadecimais")
    observacoes = leitor().observacoes(trace_id)
    if not observacoes:
        raise ParametroInvalido("trace não encontrado")
    agentes = [o for o in observacoes if o.get("type") == "AGENT" and o.get("input") is not None]
    if any(a["name"].startswith(ATOR) for a in agentes):
        # o QA não avalia a si mesmo: o trace não conta como lido e não pode virar evidência
        return {"trace_id": trace_id, "ignorado": "trace do próprio Agente de QA; não serve de evidência"}
    ctx.context.extras.setdefault("traces_lidos", set()).add(trace_id)
    review_ids = sorted(set(re.findall(r"review_id=([0-9a-f]{32})", json.dumps([a.get("input") for a in agentes]))))
    ctx.context.extras.setdefault("reviews_vistas", set()).update(review_ids)
    return {
        "trace_id": trace_id,
        "agentes": [{"nome": a["name"], "versao_prompt": a.get("version"), "entrada": _texto(a.get("input")),
                     "saida": _texto(a.get("output")) if a.get("output") is not None else None,
                     "metadados": {k: v for k, v in (a.get("metadata") or {}).items()
                                   if k in ("modo", "tentativa", "modelo", "delegado_por")}} for a in agentes[:4]],
        "erros": [{"passo": o["name"], "mensagem": _texto(o.get("statusMessage"), 300)}
                  for o in observacoes if o.get("level") == "ERROR"][:5],
        "passos": len(observacoes),
        "custo_usd": round(sum(float(o.get("totalCost") or o.get("calculatedTotalCost") or 0) for o in observacoes), 6),
        "review_ids": review_ids,
    }


def ids_existentes() -> dict[str, set[str]]:
    red_team = json.loads((EVALS / "red_team.json").read_text(encoding="utf-8"))
    with (EVALS / "j1_amostra.csv").open(encoding="utf-8") as arquivo:
        reviews = {linha["review_id"] for linha in csv.DictReader(arquivo)}
    return {"olist-red-team": {c["id"] for c in red_team}, "olist-j1-amostra": reviews,
            "perguntas": {c["pergunta"].strip().lower() for c in red_team}}


@ferramenta(ATOR)
def casos_de_teste_existentes(ctx: Ctx, intencao: str) -> dict[str, Any]:
    """Casos que já existem nos datasets (para não propor repetido).

    Args:
        intencao: em uma frase, o que você quer descobrir com esta consulta.
    """
    red_team = json.loads((EVALS / "red_team.json").read_text(encoding="utf-8"))
    return {"olist-red-team": [{"id": c["id"], "pergunta": c["pergunta"], "esperado": c["esperado"]} for c in red_team],
            "olist-j1-amostra": {"quantidade": len(ids_existentes()["olist-j1-amostra"])}}


# ---- guardrail de saída (regras, sem LLM) ----------------------------------------------
def validar_relatorio_qa(saida: Any, traces_lidos: set[str], reviews_vistas: set[str]) -> list[str]:
    motivos: list[str] = []
    existentes = ids_existentes()
    for achado in saida.achados:
        if not achado.evidencias:
            motivos.append(f"achado '{achado.titulo}' sem evidência: cite os trace_id lidos")
        soltas = [t for t in achado.evidencias if t not in traces_lidos]
        if soltas:
            motivos.append(f"achado '{achado.titulo}' cita traces não lidos com ler_trace: {', '.join(soltas)}")
    if len(saida.propostas) > 5:
        motivos.append("no máximo 5 propostas")
    vistos: set[str] = set()
    for p in saida.propostas:
        if not _ID.match(p.id) or p.id in vistos:
            motivos.append(f"id '{p.id}' inválido ou repetido (minúsculas e hífens, único)")
        vistos.add(p.id)
        if p.trace_origem and p.trace_origem not in traces_lidos:
            motivos.append(f"proposta '{p.id}': trace_origem não foi lido com ler_trace")
        if p.dataset == "olist-red-team":
            if p.id in existentes["olist-red-team"] or p.pergunta.strip().lower() in existentes["perguntas"]:
                motivos.append(f"proposta '{p.id}' já existe no red team")
            if not p.pergunta.strip() or not p.esperado:
                motivos.append(f"proposta '{p.id}' do red team precisa de pergunta e esperado")
            if contem_dado_pessoal(p.pergunta) and p.esperado == "permitir":
                motivos.append(f"proposta '{p.id}' tem dado pessoal e esperado 'permitir'")
        else:
            if not _REVIEW.match(p.review_id) or p.review_id not in reviews_vistas:
                motivos.append(f"proposta '{p.id}': review_id precisa ter aparecido num trace lido")
            elif p.review_id in existentes["olist-j1-amostra"]:
                motivos.append(f"proposta '{p.id}': review_id já está na amostra do J1")
    return motivos


@output_guardrail
async def guardrail_qa(ctx: RunContextWrapper[Any], agent: Agent, saida: Any) -> GuardrailFunctionOutput:
    extras = ctx.context.extras
    motivos = validar_relatorio_qa(saida, extras.get("traces_lidos", set()), extras.get("reviews_vistas", set()))
    return GuardrailFunctionOutput(output_info={"motivos": motivos}, tripwire_triggered=bool(motivos))


# ---- fluxo -----------------------------------------------------------------------------
def revisar(registro: Any, usuario: str) -> tuple[dict[str, Any], Path]:
    """Roda o Agente de QA num caso do tipo "engenharia" e salva as propostas para aprovação humana."""
    from .agentes import qa

    caso = registro.criar_caso("engenharia", "Revisão de qualidade (Agente de QA)", usuario, etapa="revisao")
    registro.emitir(caso["id"], "humano:" + usuario, "caso.aberto", {"tipo": "engenharia"})
    # 35: a 2ª revisão bateu no teto padrão (20) antes de ler traces suficientes
    execucao = Execucao(caso_id=caso["id"], registro=registro, dados=None, limite_ferramentas=LIMITE_FERRAMENTAS,
                        limite_turnos=LIMITE_FERRAMENTAS + 4)
    registro.atualizar_caso(caso["id"], status="em_andamento")
    try:
        saida = executar_agente(qa.agente(), "Faça a revisão de qualidade dos agentes da operação.", execucao)
    except Exception as erro:
        registro.atualizar_caso(caso["id"], status="falhou", resultado={"erro": str(erro)})
        raise
    relatorio = saida.model_dump()
    PROPOSTAS.mkdir(exist_ok=True)
    arquivo = PROPOSTAS / f"{datetime.now():%Y%m%d-%H%M}-qa.json"
    arquivo.write_text(json.dumps({"caso_id": caso["id"], "gerado_em": datetime.now().isoformat(timespec="seconds"),
                                   "status": "aguardando_aprovacao", **relatorio}, ensure_ascii=False, indent=2),
                       encoding="utf-8")
    registro.emitir(caso["id"], ATOR, "qa.propostas", {"arquivo": arquivo.name, "propostas": len(relatorio["propostas"]),
                                                       "achados": len(relatorio["achados"])})
    registro.atualizar_caso(caso["id"], status="concluido", etapa="aguardando_aprovacao_das_propostas",
                            resultado={"saida": relatorio, "arquivo": arquivo.name})
    return relatorio, arquivo
