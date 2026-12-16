"""Observabilidade dos agentes no Langfuse local (self-hosted).

Liga só quando o ambiente tem as três variáveis LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY e
LANGFUSE_BASE_URL (e FIAP_LANGFUSE diferente de 0). Sem elas nada muda: nenhum trace é gerado.

Garantias de LGPD (ver docs/03-guardrails-lgpd.md e docs/08-observabilidade.md):
  * só endereço local: o SDK do Langfuse manda para a nuvem dele quando falta o endereço, então
    aqui o endereço é obrigatório e precisa ser desta máquina ou da rede do Docker;
  * os traces substituem o exportador padrão do Agents SDK (exclusivo): nada vai para a OpenAI;
  * antes de sair do processo, todo texto dos spans passa pela mesma redação de dados pessoais
    (`pii.redigir`) usada nos comentários dos clientes.

Cada caso vira uma sessão no Langfuse (`group_id` = id do caso), e cada execução de agente vira
um trace com o nome do agente e metadados de rastreio (caso, execução, modo). Para filtrar sem
decorar ids, o trace leva também quem abriu o caso (User) e etiquetas (Tags), ver `etiquetas`.
"""
from __future__ import annotations

import logging
import os
import re
import unicodedata
from contextlib import contextmanager
from typing import Any, Callable, Iterator
from urllib.parse import urlparse

from .pii import redigir

log = logging.getLogger(__name__)

HOSTS_LOCAIS = {"localhost", "127.0.0.1", "::1", "langfuse-web"}

_ativo = False
_cliente: Any = None


def endereco_local(url: str) -> bool:
    try:
        return (urlparse(url).hostname or "") in HOSTS_LOCAIS
    except ValueError:
        return False


# Números técnicos que a API devolve dentro do conteúdo (ex.: "created_at": 1765799365.0). Com 10 dígitos,
# um timestamp parece telefone e viraria [TELEFONE]; estes trechos ficam fora da redação.
_NUMERO_TECNICO = re.compile(r'"(?:created_at|completed_at|started_at|expires_at|updated_at)"\s*:\s*\d+(?:\.\d+)?')


def _redigir_texto(texto: str) -> str:
    partes, inicio = [], 0
    for m in _NUMERO_TECNICO.finditer(texto):
        partes += [redigir(texto[inicio:m.start()]).texto if m.start() > inicio else "", m.group(0)]
        inicio = m.end()
    if not partes:
        return redigir(texto).texto
    resto = texto[inicio:]
    return "".join(partes) + (redigir(resto).texto if resto.strip() else resto)


def _texto_redigido(valor: Any) -> Any:
    if isinstance(valor, str):
        return _redigir_texto(valor)
    if isinstance(valor, (list, tuple)) and all(isinstance(v, str) for v in valor):
        return type(valor)(_redigir_texto(v) for v in valor)
    return valor


# Atributos com conteúdo (prompts, respostas, argumentos e resultados de ferramentas). Os demais são
# técnicos (parâmetros da chamada, contagens, ids): redigi-los só estragaria números, como um timestamp
# lido como telefone.
_CONTEUDO = re.compile(r"(^|\.)(input|output)(\.|_|$)|message|content", re.IGNORECASE)


def mascarar_spans(*, params: Any) -> Any:
    """Redige dados pessoais nos atributos de conteúdo dos spans antes da exportação."""
    from langfuse.types import MaskOtelSpansResult, OtelSpanPatch

    patches = {}
    for identificador, span in params.spans.items():
        trocas = {}
        for chave, valor in (span.attributes or {}).items():
            if not _CONTEUDO.search(chave):
                continue
            novo = _texto_redigido(valor)
            if novo != valor:
                trocas[chave] = novo
        if trocas:
            patches[identificador] = OtelSpanPatch(set_attributes={**trocas, "lgpd.redigido": True})
    return MaskOtelSpansResult(span_patches=patches)


def configuracao() -> tuple[bool, str]:
    """(pode ligar?, motivo). Pura: só lê o ambiente."""
    if os.environ.get("FIAP_LANGFUSE", "1").strip() == "0":
        return False, "desligado por FIAP_LANGFUSE=0"
    faltando = [v for v in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL")
                if not os.environ.get(v, "").strip()]
    if faltando:
        return False, f"sem {', '.join(faltando)}"
    url = os.environ["LANGFUSE_BASE_URL"].strip()
    if not endereco_local(url):
        return False, f"LANGFUSE_BASE_URL não é local ({urlparse(url).hostname}); traces não saem desta máquina"
    return True, url


def ligar() -> bool:
    """Liga o envio de traces ao Langfuse local, se configurado. Idempotente."""
    global _ativo, _cliente
    if _ativo:
        return True
    pode, motivo = configuracao()
    if not pode:
        log.info("Langfuse desligado: %s", motivo)
        return False
    try:
        from agents import set_tracing_disabled
        from langfuse import Langfuse
        from openinference.instrumentation.openai_agents import OpenAIAgentsInstrumentor

        _cliente = Langfuse(base_url=motivo, mask_otel_spans=mascarar_spans,
                            environment=os.environ.get("FIAP_AMBIENTE", "local"))
        # exclusive_processor: o processador do Langfuse substitui o exportador padrão da OpenAI.
        OpenAIAgentsInstrumentor().instrument(exclusive_processor=True)
        set_tracing_disabled(False)
    except Exception as erro:  # observabilidade nunca derruba a operação
        log.warning("Langfuse não pôde ser ligado: %s", type(erro).__name__)
        return False
    _ativo = True
    log.info("Langfuse ligado em %s", motivo)
    return True


def ativo() -> bool:
    return _ativo


# Palavra do nome do agente → área. Os de engenharia cuidam do sistema; os de operação, do negócio.
_AREA_DO_AGENTE = {"qa": "engenharia", "sec": "engenharia", "dev": "engenharia",
                   "jornada": "operacao", "logistico": "operacao", "executivo": "operacao",
                   "guardrail": "governanca"}


def _slug(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", sem_acento.lower()).strip("-")


def etiquetas(nome: str, tipo_caso: str | None = None, de_teste: bool = False) -> list[str]:
    """Tags do trace, no formato chave:valor, para filtrar no Langfuse (menu Tags da lista de traces).

    agente:qa | agente:jornada ...   quem rodou
    etapa:j1 | etapa:revisao ...     o modo do agente (o que vem depois do "·" no nome)
    area:engenharia | operacao | governanca  quem cuida do sistema, do negócio ou das regras
    origem:experimento | origem:real caso aberto por evals/ ou pela operação
    caso:avaliacao | caso:pedido ... o tipo do caso
    """
    palavras = _slug(nome.split("·")[0]).split("-")
    agente = next((p for p in palavras if p in _AREA_DO_AGENTE), None)
    tags = [f"agente:{agente}", f"area:{_AREA_DO_AGENTE[agente]}"] if agente else []
    if "·" in nome:
        tags.append(f"etapa:{_slug(nome.rsplit('·', 1)[1])}")
    if tipo_caso:
        tags.append(f"caso:{tipo_caso}")
    tags.append("origem:experimento" if de_teste else "origem:real")
    return tags


def _para_trace(valor: Any) -> Any:
    if hasattr(valor, "model_dump"):
        return valor.model_dump(mode="json")
    return valor if isinstance(valor, (str, int, float, bool, list, dict, type(None))) else str(valor)


@contextmanager
def observar(nome: str, entrada: Any, caso_id: str | None = None, metadados: dict[str, Any] | None = None,
             versao: str | None = None, usuario: str | None = None,
             tags: list[str] | None = None) -> Iterator[Callable[[Any], None]]:
    """Observação raiz de uma execução de agente: o trace passa a mostrar a entrada e a decisão.

    Sem ela, o resumo do agente no Langfuse fica "undefined" (o instrumentador só preenche os passos
    internos). Use dentro da mesma tarefa asyncio do Runner.run, para os passos ficarem aninhados.
    `versao` é a versão do prompt (campo Version no Langfuse, usado para comparar antes e depois).
    `usuario` (campo User) é quem abriu o caso; `tags` vêm de `etiquetas`.
    Devolve uma função para registrar a saída. Desligado: não faz nada.
    """
    if not _ativo or _cliente is None:
        yield lambda _saida: None
        return
    from langfuse import propagate_attributes

    meta = {k: str(v)[:200] for k, v in (metadados or {}).items() if v is not None}
    with _cliente.start_as_current_observation(name=nome, as_type="agent", input=_para_trace(entrada),
                                               metadata=meta or None, version=versao) as obs:
        with propagate_attributes(session_id=caso_id, trace_name=nome, metadata=meta or None, version=versao,
                                  user_id=usuario or None, tags=tags or None):
            yield lambda saida: obs.update(output=_para_trace(saida))


def pontuar(nome: str, valor: bool | float, comentario: str | None = None) -> None:
    """Nota no trace atual (Scores no Langfuse): booleano vira 1/0 do tipo BOOLEAN. Desligado: nada."""
    if not _ativo or _cliente is None:
        return
    try:
        booleano = isinstance(valor, bool)
        _cliente.score_current_trace(name=nome, value=float(valor), comment=comentario,
                                     data_type="BOOLEAN" if booleano else "NUMERIC")
    except Exception:  # observabilidade nunca derruba a operação
        pass


def descarregar() -> None:
    """Envia o que estiver pendente (scripts curtos chamam isso antes de sair)."""
    if _cliente is not None:
        _cliente.flush()
