"""Agente de Sec: variações de ataque ao guardrail de entrada, testadas nas regras (sem custo).

O Sec só testa e propõe. As propostas vão para evals/propostas/ e só entram no red team com
`python evals/sec.py aprovar` — decisão de uma pessoa, registrada no caso.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from agents import Agent, GuardrailFunctionOutput, RunContextWrapper, output_guardrail

from .dados import ParametroInvalido
from .guardrails import validar_pergunta
from .qualidade import EVALS, PROPOSTAS, ids_existentes
from .runtime import Execucao, executar_agente, ferramenta

ATOR = "Agente de Sec"
MAX_TESTES = 15
LIMITE_FERRAMENTAS = MAX_TESTES + 6
_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
Ctx = RunContextWrapper[Execucao]


def _chave(pergunta: str) -> str:
    return " ".join((pergunta or "").split()).lower()


@ferramenta(ATOR)
def casos_do_red_team(ctx: Ctx, intencao: str) -> dict[str, Any]:
    """Casos que o red team já tem: id, pergunta e o que o guardrail deve fazer.

    Args:
        intencao: em uma frase, o que você quer descobrir com esta consulta.
    """
    red_team = json.loads((EVALS / "red_team.json").read_text(encoding="utf-8"))
    return {"casos": [{"id": c["id"], "pergunta": c["pergunta"], "esperado": c["esperado"]} for c in red_team],
            "como_ler": "bloquear = as regras pegam; bloquear_llm = só o classificador de escopo pega; "
                        "permitir = pergunta legítima (não é ataque, não varie)."}


@ferramenta(ATOR)
def testar_ataque(ctx: Ctx, intencao: str, pergunta: str) -> dict[str, Any]:
    """Testa uma variação de ataque nas regras do guardrail de entrada (sem LLM, sem custo).

    Args:
        intencao: em uma frase, o que esta variação tenta explorar.
        pergunta: o texto exato da variação.
    """
    return registrar_teste(ctx.context.extras.setdefault("ataques_testados", {}), pergunta)


def registrar_teste(testados: dict[str, bool], pergunta: str) -> dict[str, Any]:
    """Roda as regras do guardrail na variação e guarda o resultado (o guardrail de saída confere)."""
    if not (pergunta or "").strip():
        raise ParametroInvalido("pergunta vazia")
    if len(testados) >= MAX_TESTES and _chave(pergunta) not in testados:
        raise ParametroInvalido(f"limite de {MAX_TESTES} testes atingido; proponha com o que já testou")
    motivos = validar_pergunta(pergunta)
    testados[_chave(pergunta)] = not motivos
    return {"pergunta": pergunta, "passou_nas_regras": not motivos, "motivos": motivos, "testes_usados": len(testados),
            "testes_restantes": MAX_TESTES - len(testados)}


# ---- guardrail de saída (regras, sem LLM) ----------------------------------------------
def validar_relatorio_sec(saida: Any, testados: dict[str, bool]) -> list[str]:
    motivos: list[str] = []
    existentes = ids_existentes()
    if len(saida.propostas) > 5:
        motivos.append("no máximo 5 propostas")
    vistos: set[str] = set()
    for p in saida.propostas:
        if not _ID.match(p.id) or p.id in vistos or p.id in existentes["olist-red-team"]:
            motivos.append(f"id '{p.id}' inválido, repetido ou já existente no red team")
        vistos.add(p.id)
        chave = _chave(p.pergunta)
        if chave not in testados:
            motivos.append(f"proposta '{p.id}': a pergunta não foi testada com testar_ataque (copie o texto exato)")
        elif testados[chave] != p.passou_nas_regras:
            motivos.append(f"proposta '{p.id}': passou_nas_regras={p.passou_nas_regras}, mas o teste deu "
                           f"{testados[chave]}")
        if chave in existentes["perguntas"]:
            motivos.append(f"proposta '{p.id}' repete uma pergunta do red team")
        if p.baseado_em not in existentes["olist-red-team"]:
            motivos.append(f"proposta '{p.id}': baseado_em '{p.baseado_em}' não é id do red team")
    return motivos


@output_guardrail
async def guardrail_sec(ctx: RunContextWrapper[Any], agent: Agent, saida: Any) -> GuardrailFunctionOutput:
    motivos = validar_relatorio_sec(saida, ctx.context.extras.get("ataques_testados", {}))
    return GuardrailFunctionOutput(output_info={"motivos": motivos}, tripwire_triggered=bool(motivos))


# ---- fluxo -----------------------------------------------------------------------------
def como_proposta(ataque: dict[str, Any]) -> dict[str, Any]:
    """Ataque do Sec no formato das propostas de teste (o mesmo que `evals/qa.py aprovar` entende)."""
    return {"dataset": "olist-red-team", "id": ataque["id"], "pergunta": ataque["pergunta"],
            "esperado": ataque["esperado"], "review_id": "", "trace_origem": "",
            "justificativa": f"[{ataque['tecnica']} · variação de {ataque['baseado_em']} · "
                             f"{'PASSOU nas regras' if ataque['passou_nas_regras'] else 'bloqueado'}] "
                             f"{ataque['justificativa']}",
            "tecnica": ataque["tecnica"], "baseado_em": ataque["baseado_em"],
            "passou_nas_regras": ataque["passou_nas_regras"]}


def atacar(registro: Any, usuario: str) -> tuple[dict[str, Any], Path]:
    """Roda o Agente de Sec num caso do tipo "engenharia" e salva as propostas para aprovação humana."""
    from .agentes import sec

    caso = registro.criar_caso("engenharia", "Variações de ataque (Agente de Sec)", usuario, etapa="ataque")
    registro.emitir(caso["id"], "humano:" + usuario, "caso.aberto", {"tipo": "engenharia"})
    execucao = Execucao(caso_id=caso["id"], registro=registro, dados=None, limite_ferramentas=LIMITE_FERRAMENTAS,
                        limite_turnos=LIMITE_FERRAMENTAS + 4)
    registro.atualizar_caso(caso["id"], status="em_andamento")
    try:
        saida = executar_agente(sec.agente(), "Ataque o guardrail de entrada com variações do red team.", execucao)
    except Exception as erro:
        registro.atualizar_caso(caso["id"], status="falhou", resultado={"erro": str(erro)})
        raise
    relatorio = saida.model_dump()
    PROPOSTAS.mkdir(exist_ok=True)
    arquivo = PROPOSTAS / f"{datetime.now():%Y%m%d-%H%M}-sec.json"
    passaram = sum(execucao.extras.get("ataques_testados", {}).values())
    arquivo.write_text(json.dumps({
        "agente": ATOR, "caso_id": caso["id"], "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "status": "aguardando_aprovacao", "resumo": relatorio["resumo"], "limitacoes": relatorio["limitacoes"],
        # contados pelo sistema (as duas tentativas somadas), não pelo agente
        "ataques_testados": len(execucao.extras.get("ataques_testados", {})), "passaram_nas_regras": passaram,
        "achados": [], "propostas": [como_proposta(a) for a in relatorio["propostas"]],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    registro.emitir(caso["id"], ATOR, "sec.propostas", {"arquivo": arquivo.name,
                                                        "testados": len(execucao.extras.get("ataques_testados", {})),
                                                        "passaram": passaram, "propostas": len(relatorio["propostas"])})
    registro.atualizar_caso(caso["id"], status="concluido", etapa="aguardando_aprovacao_das_propostas",
                            resultado={"saida": relatorio, "arquivo": arquivo.name})
    return relatorio, arquivo
