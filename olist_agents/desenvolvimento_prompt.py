"""Agente de Dev, modo prompt: reforça o prompt do J1 para reduzir recusas do guardrail de saída.

Escopo fechado: só ACRESCENTA texto a `olist_agents/agentes/jornada/j1_avaliacao.md` (nunca apaga
instrução). A mudança é medida de verdade: numa cópia isolada (git worktree), o J1 roda nas mesmas
avaliações da linha de base (evals/linha_de_base_j1.json) e só vira branch se tiver menos recusas e
nenhuma falha a mais. Isso custa: ~US$ 0,005 por avaliação, mais o agente.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from agents import Agent, GuardrailFunctionOutput, RunContextWrapper, output_guardrail

from .dados import ParametroInvalido
from .desenvolvimento import _git
from .qualidade import EVALS, PROPOSTAS, RAIZ
from .runtime import Execucao, executar_agente, ferramenta

ATOR = "Agente de Dev"
PROMPT_J1 = Path("olist_agents") / "agentes" / "jornada" / "j1_avaliacao.md"
LINHA_DE_BASE = EVALS / "linha_de_base_j1.json"
SEM_RECUSA_NA_AMOSTRA = 9  # avaliações sem recusa que entram na comparação, para pegar regressão
MAX_ACRESCIMO = 900
MAX_SIMULACOES = 6
CUSTO_POR_AVALIACAO = 0.005
Ctx = RunContextWrapper[Execucao]


def linha_de_base() -> dict[str, Any]:
    if not LINHA_DE_BASE.exists():
        raise ParametroInvalido("sem evals/linha_de_base_j1.json: rode experimentos.py j1 --saida nele primeiro")
    return json.loads(LINHA_DE_BASE.read_text(encoding="utf-8"))


def amostra(base: dict[str, Any]) -> list[str]:
    """Todas as avaliações que tiveram recusa e algumas sem recusa (ordem fixa, para repetir a comparação).

    Se a linha de base já traz a lista ("amostra"), ela vale: a comparação fica sempre nas mesmas avaliações."""
    if base.get("amostra"):
        return list(base["amostra"])
    itens = base["itens"]
    com = sorted(r for r, i in itens.items() if i["recusas_guardrail"])
    sem = sorted(r for r, i in itens.items() if not i["recusas_guardrail"])[:SEM_RECUSA_NA_AMOSTRA]
    return com + sem


def resumo(itens: dict[str, Any], reviews: list[str]) -> dict[str, Any]:
    sel = [itens[r] for r in reviews if r in itens]
    return {"avaliacoes": len(sel),
            "com_recusa": sum(1 for i in sel if i["recusas_guardrail"]),
            "falhas": sum(1 for i in sel if i.get("erro")),
            "para_pessoa": sum(1 for i in sel if i.get("caminho") == "encaminhar_humano"
                               or i.get("status") == "aguardando_humano"),
            "custo_usd": round(sum(float(i.get("custo_usd") or 0) for i in sel), 4)}


def comparar(base: dict[str, Any], nova: dict[str, Any], reviews: list[str]) -> dict[str, Any]:
    antes, depois = resumo(base, reviews), resumo(nova, reviews)
    mudou = [r for r in reviews if r in base and r in nova and base[r].get("caminho") != nova[r].get("caminho")]
    # critério: menos recusas e nenhuma falha a mais (o caminho pode mudar: a pessoa revisa no PR)
    return {"antes": antes, "depois": depois, "caminho_mudou": mudou,
            "melhorou": depois["com_recusa"] < antes["com_recusa"] and depois["falhas"] <= antes["falhas"]}


def editar(texto: str, trecho_antigo: str, trecho_novo: str) -> str:
    """Aplica a edição se ela só acrescenta texto. Pura."""
    if not trecho_antigo.strip() or texto.count(trecho_antigo) != 1:
        raise ParametroInvalido("trecho_antigo precisa aparecer exatamente uma vez no prompt (copie do ler_prompt_j1)")
    if trecho_antigo not in trecho_novo:
        raise ParametroInvalido("só é permitido acrescentar: trecho_novo tem de conter o trecho_antigo inteiro")
    if len(trecho_novo) - len(trecho_antigo) > MAX_ACRESCIMO:
        raise ParametroInvalido(f"acréscimo maior que {MAX_ACRESCIMO} caracteres")
    return texto.replace(trecho_antigo, trecho_novo)


# ---- ferramentas -----------------------------------------------------------------------
@ferramenta(ATOR)
def recusas_do_j1(ctx: Ctx, intencao: str) -> dict[str, Any]:
    """Por que o guardrail de saída recusou respostas do J1 na linha de base: motivos e contagem.

    Args:
        intencao: em uma frase, o que você quer descobrir com esta consulta.
    """
    base = linha_de_base()
    registro = ctx.context.registro
    motivos: Counter[str] = Counter()
    exemplos = []
    for review, item in base["itens"].items():
        if not item["recusas_guardrail"]:
            continue
        for e in registro.listar_eventos(item["caso_id"]):
            if e["tipo"] == "guardrail.saida_recusada":
                for m in e["dados"].get("motivos", []):
                    motivos[m] += 1
        if len(exemplos) < 5:
            exemplos.append({"review_id": review, "caminho_final": item["caminho"], "falhou": bool(item["erro"])})
    return {"prompt_versao": base["prompt_versao"], "avaliacoes": len(base["itens"]),
            "com_recusa": sum(1 for i in base["itens"].values() if i["recusas_guardrail"]),
            "falhas_apos_autocorrecao": sum(1 for i in base["itens"].values() if i["erro"]),
            "motivos": [{"motivo": m, "vezes": n} for m, n in motivos.most_common()], "exemplos": exemplos}


@ferramenta(ATOR)
def ler_prompt_j1(ctx: Ctx, intencao: str) -> dict[str, Any]:
    """O prompt atual do modo J1 do Agente da Jornada (arquivo .md versionado).

    Args:
        intencao: em uma frase, o que você procura no prompt.
    """
    return {"arquivo": str(PROMPT_J1).replace("\\", "/"), "texto": (RAIZ / PROMPT_J1).read_text(encoding="utf-8")}


@ferramenta(ATOR)
def simular_edicao(ctx: Ctx, intencao: str, trecho_antigo: str, trecho_novo: str) -> dict[str, Any]:
    """Confere uma edição do prompt sem aplicar: o trecho existe uma vez, só acrescenta e cabe no limite.

    Args:
        intencao: em uma frase, que recusa esta edição tenta evitar.
        trecho_antigo: trecho exato do prompt atual (aparece uma vez).
        trecho_novo: o mesmo trecho com o acréscimo.
    """
    simuladas: list[tuple[str, str]] = ctx.context.extras.setdefault("edicoes_simuladas", [])
    if len(simuladas) >= MAX_SIMULACOES:
        raise ParametroInvalido(f"limite de {MAX_SIMULACOES} simulações; proponha com o que já tem")
    texto = (RAIZ / PROMPT_J1).read_text(encoding="utf-8")
    novo = editar(texto, trecho_antigo, trecho_novo)
    simuladas.append((trecho_antigo, trecho_novo))
    return {"valida": True, "acrescimo": trecho_novo.replace(trecho_antigo, "", 1).strip(),
            "caracteres_acrescentados": len(novo) - len(texto)}


# ---- guardrail de saída (regras, sem LLM) ----------------------------------------------
def validar_proposta_prompt(saida: Any, simuladas: list[tuple[str, str]]) -> list[str]:
    if (saida.trecho_antigo, saida.trecho_novo) not in simuladas:
        return ["a edição proposta não foi conferida com simular_edicao (copie exatamente o par simulado)"]
    try:
        editar((RAIZ / PROMPT_J1).read_text(encoding="utf-8"), saida.trecho_antigo, saida.trecho_novo)
    except ParametroInvalido as erro:
        return [str(erro)]
    return []


@output_guardrail
async def guardrail_dev_prompt(ctx: RunContextWrapper[Any], agent: Agent, saida: Any) -> GuardrailFunctionOutput:
    motivos = validar_proposta_prompt(saida, ctx.context.extras.get("edicoes_simuladas", []))
    return GuardrailFunctionOutput(output_info={"motivos": motivos}, tripwire_triggered=bool(motivos))


# ---- medir na cópia isolada e entregar -------------------------------------------------
def medir_e_entregar(proposta: dict[str, Any], reviews: list[str], enviar: bool) -> dict[str, Any]:
    base = linha_de_base()
    carimbo = datetime.now().strftime("%Y%m%d-%H%M")
    branch = f"dev/prompt-j1-{carimbo}"
    pasta = Path(tempfile.mkdtemp(prefix="olist-dev-"))
    pasta.rmdir()
    _git("worktree", "add", "-b", branch, str(pasta), "HEAD")
    entrega: dict[str, Any] = {"branch": branch, "passou": False}
    try:
        alvo = pasta / PROMPT_J1
        alvo.write_text(editar(alvo.read_text(encoding="utf-8"), proposta["trecho_antigo"], proposta["trecho_novo"]),
                        encoding="utf-8")
        testes = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], cwd=pasta,
                                capture_output=True, text=True, encoding="utf-8", errors="replace")
        if testes.returncode != 0:
            entrega["verificacao"] = "testes falharam:\n" + testes.stderr[-1500:]
            return entrega
        saida = pasta / "resultado_j1.json"
        rodada = subprocess.run([sys.executable, "evals/experimentos.py", "j1", "--reviews", ",".join(reviews),
                                 "--saida", str(saida), "--confirm"], cwd=pasta, env=os.environ.copy(),
                                capture_output=True, text=True, encoding="utf-8", errors="replace")
        if rodada.returncode != 0 or not saida.exists():
            entrega["verificacao"] = "experimento falhou:\n" + (rodada.stderr or rodada.stdout)[-1500:]
            return entrega
        nova = json.loads(saida.read_text(encoding="utf-8"))
        comparacao = comparar(base["itens"], nova["itens"], reviews)
        a, d = comparacao["antes"], comparacao["depois"]
        entrega.update(rodada=nova["rodada"], prompt_versao=nova["prompt_versao"], comparacao=comparacao,
                       passou=comparacao["melhorou"],
                       verificacao=(f"{len(reviews)} avaliações · com recusa {a['com_recusa']} → {d['com_recusa']} · "
                                    f"falhas {a['falhas']} → {d['falhas']} · para pessoa {a['para_pessoa']} → "
                                    f"{d['para_pessoa']} · caminho mudou em {len(comparacao['caminho_mudou'])}"))
        if not entrega["passou"]:
            return entrega
        mensagem = (f"Prompt J1: {proposta['resumo'][:60]}\n\n{proposta['justificativa']}\n\n"
                    f"Medido na cópia isolada (prompt {base['prompt_versao']} → {nova['prompt_versao']}):\n"
                    f"{entrega['verificacao']}\nRodada no Langfuse: {nova['rodada']}\n\n"
                    "Proposto pelo Agente de Dev; o merge é de uma pessoa.")
        _git("add", str(PROMPT_J1).replace("\\", "/"), cwd=pasta)
        _git("-c", "user.name=Agente de Dev (olist-agents)", "-c", "user.email=agente-dev@olist-agents.local",
             "commit", "-q", "-m", mensagem, cwd=pasta)
        entrega["commit"] = _git("rev-parse", "--short", "HEAD", cwd=pasta)
        if enviar:
            _git("push", "-q", "-u", "origin", branch, cwd=pasta)
            remoto = _git("remote", "get-url", "origin").removesuffix(".git")
            entrega["link_pr"] = f"{remoto}/compare/main...{branch}?expand=1"
        return entrega
    finally:
        _git("worktree", "remove", "--force", str(pasta))
        if not entrega.get("commit"):
            _git("branch", "-D", branch)
            entrega["branch"] = None


def estimativa() -> tuple[list[str], float]:
    reviews = amostra(linha_de_base())
    return reviews, round(len(reviews) * CUSTO_POR_AVALIACAO + 0.02, 2)


def corrigir_prompt(registro: Any, usuario: str, enviar: bool = False) -> tuple[dict[str, Any], Path]:
    from .agentes import dev
    from .agentes.base import versao_prompt
    from .agentes.jornada import agente_j1

    base = linha_de_base()
    if versao_prompt(agente_j1()) != base["prompt_versao"]:
        raise ParametroInvalido(f"a linha de base é do prompt {base['prompt_versao']}, mas o J1 da main mudou: "
                                "refaça a linha de base com experimentos.py j1 --saida evals/linha_de_base_j1.json")
    reviews = amostra(base)
    caso = registro.criar_caso("engenharia", "Ajuste de prompt do J1 (Agente de Dev)", usuario, etapa="correcao")
    registro.emitir(caso["id"], "humano:" + usuario, "caso.aberto", {"tipo": "engenharia", "avaliacoes": len(reviews)})
    execucao = Execucao(caso_id=caso["id"], registro=registro, dados=None, limite_ferramentas=12, limite_turnos=16)
    registro.atualizar_caso(caso["id"], status="em_andamento")
    try:
        saida = executar_agente(dev.agente_prompt(), "Reforce o prompt do J1 para reduzir as recusas do guardrail.",
                                execucao)
        proposta = saida.model_dump()
        entrega = medir_e_entregar(proposta, reviews, enviar)
    except Exception as erro:
        registro.atualizar_caso(caso["id"], status="falhou", resultado={"erro": str(erro)[:500]})
        raise
    PROPOSTAS.mkdir(exist_ok=True)
    arquivo = PROPOSTAS / f"{datetime.now():%Y%m%d-%H%M}-dev-prompt.json"
    arquivo.write_text(json.dumps({"agente": ATOR, "modo": "prompt", "caso_id": caso["id"],
                                   "gerado_em": datetime.now().isoformat(timespec="seconds"),
                                   "avaliacoes": reviews, **proposta, "entrega": entrega},
                                  ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    registro.emitir(caso["id"], ATOR, "dev.entrega", {"arquivo": arquivo.name, "passou": entrega.get("passou"),
                                                      "verificacao": entrega.get("verificacao"),
                                                      "link_pr": entrega.get("link_pr")})
    etapa = "aguardando_revisao_do_pr" if entrega.get("link_pr") else (
        "verificada_sem_envio" if entrega.get("passou") else "verificacao_falhou")
    registro.atualizar_caso(caso["id"], status="concluido" if entrega.get("passou") else "aguardando_humano",
                            etapa=etapa, resultado={"saida": proposta, "entrega": entrega})
    return {**proposta, "entrega": entrega}, arquivo


def medir_arquivo(arquivo: Path, registro: Any, usuario: str, enviar: bool) -> dict[str, Any]:
    """Mede de novo uma proposta de prompt já salva, sem chamar o agente (ex.: depois de refazer a linha de base)."""
    from .agentes.base import versao_prompt
    from .agentes.jornada import agente_j1

    dados = json.loads(Path(arquivo).read_text(encoding="utf-8"))
    base = linha_de_base()
    if versao_prompt(agente_j1()) != base["prompt_versao"]:
        raise ParametroInvalido("a linha de base não é do prompt atual da main: refaça-a antes de medir")
    editar((RAIZ / PROMPT_J1).read_text(encoding="utf-8"), dados["trecho_antigo"], dados["trecho_novo"])
    entrega = medir_e_entregar(dados, amostra(base), enviar)
    dados.setdefault("remedicoes", []).append({"por": usuario, "em": datetime.now().isoformat(timespec="seconds"),
                                               "linha_de_base": base["rodada"], **entrega})
    dados["entrega"] = entrega
    Path(arquivo).write_text(json.dumps(dados, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    registro.emitir(dados["caso_id"], "humano:" + usuario, "dev.remedicao",
                    {"arquivo": Path(arquivo).name, "passou": entrega.get("passou"),
                     "verificacao": entrega.get("verificacao"), "link_pr": entrega.get("link_pr")})
    return entrega
