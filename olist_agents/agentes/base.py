"""Montagem dos agentes: instruções = persona + prompt do modo (arquivos .md versionados)."""
import hashlib
from pathlib import Path

from agents import Agent, ModelSettings

from ..config import settings

PASTA = Path(__file__).parent
# Testes injetam aqui um modelo roteirizado (agents.testing.ScriptedModel); nunca usado em produção.
MODELO_TESTE = None


def instrucoes(agente: str, modo: str) -> str:
    persona = (PASTA / agente / "persona.md").read_text(encoding="utf-8")
    prompt = (PASTA / agente / f"{modo}.md").read_text(encoding="utf-8")
    return f"{persona}\n\n{prompt}"


def versao_prompt(agente: Agent) -> str | None:
    """Impressão digital das instruções do agente (8 primeiros caracteres do SHA-256).

    Muda sempre que a persona ou o prompt do modo mudam: no Langfuse, filtrar por versão mostra o
    "antes e depois" de uma alteração de prompt. Instruções dinâmicas (função) não têm versão.
    """
    if not isinstance(agente.instructions, str):
        return None
    return hashlib.sha256(agente.instructions.encode("utf-8")).hexdigest()[:8]


def criar(nome: str, agente: str, modo: str, ferramentas: list, saida: type, guardrails_saida: list | None = None,
          guardrails_entrada: list | None = None, modelo: str | None = None) -> Agent:
    return Agent(
        name=nome,
        instructions=instrucoes(agente, modo),
        model=MODELO_TESTE or modelo or settings.openai_model,
        model_settings=ModelSettings(temperature=0.2),
        tools=ferramentas,
        output_type=saida,
        output_guardrails=guardrails_saida or [],
        input_guardrails=guardrails_entrada or [],
    )
