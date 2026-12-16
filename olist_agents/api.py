"""API HTTP (FastAPI). Rodar: uvicorn olist_agents.api:app --port 8000

Rotas principais (todas exigem o cabeçalho X-Local-User, identidade local de demonstração):
  GET  /saude                     estado do banco, do modelo e do orçamento
  GET  /agentes                   fichas dos agentes (persona, prompts, ferramentas, guardrails)
  GET  /avaliacoes                avaliações negativas reais para tratar (J1)
  GET  /pedidos/em-risco          pedidos que passaram do limite de postagem (L1, simulação)
  POST /casos/avaliacao, /casos/pedido   o caso chega ao Agente Executivo (triagem → delegação → avaliação)
  /reproducao/rodadas             reprodução SIMULADA de eventos históricos (iniciar, pausar, retomar, parar)
  POST /casos/{id}/transporte     etapa L2 → J2          POST /casos/pergunta    pergunta à diretoria (E2)
  POST /casos/resumo              resumo executivo (E1)
  GET  /casos, /casos/{id}, /casos/{id}/eventos?apos=N   acompanhamento ao vivo (polling)
  GET  /aprovacoes, POST /aprovacoes/{id}                supervisão humana
  GET  /indicadores               números da base para o painel
"""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from . import db
from .agentes import catalogo
from .conhecimento import criar_embedder
from .config import settings
from .dados import DadosHistoricos, ParametroInvalido
from .fluxos import CasoRecusado, Orquestrador
from .fila import FilaDeCasos
from .registro import RegistroPostgres
from .reproducao import ReprodutorHistorico, RodadaInvalida

log = logging.getLogger("olist_agents")
app = FastAPI(title="Olist Agents FIAP", version="3.0",
              description="Protótipo multiagente da Fase 3 — dados históricos Olist 2016–2018.")

_estado: dict[str, Any] = {}
_executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="caso")
_lock = threading.Lock()


def orquestrador() -> Orquestrador:
    with _lock:
        if "orq" not in _estado:
            _estado["orq"] = Orquestrador(RegistroPostgres(), DadosHistoricos(), criar_embedder())
        return _estado["orq"]


def fila() -> FilaDeCasos:
    """Trabalhadores automáticos que atendem os casos em paralelo (ligados ao subir a API)."""
    orq = orquestrador()
    with _lock:
        if "fila" not in _estado:
            _estado["fila"] = FilaDeCasos(orq)
            _estado["fila"].iniciar()
        return _estado["fila"]


@app.on_event("startup")
def _ligar_fila() -> None:
    try:
        fila()
    except Exception as erro:  # sem banco na subida: a fila liga no primeiro uso
        log.warning("fila não iniciada na subida: %s", erro)


def reprodutor() -> ReprodutorHistorico:
    orq = orquestrador()
    fila_de_casos = fila()
    with _lock:
        if "rep" not in _estado:
            _estado["rep"] = ReprodutorHistorico(orq, fila_de_casos)
            try:
                _estado["rep"].recuperar()
            except Exception as erro:
                log.warning("não foi possível recuperar rodadas: %s", erro)
        return _estado["rep"]


def usuario(x_local_user: str | None = Header(default=None)) -> str:
    if not x_local_user or not x_local_user.strip():
        raise HTTPException(401, "Informe o cabeçalho X-Local-User (identidade local de demonstração).")
    return x_local_user.strip()[:60]


def _em_segundo_plano(func: Callable, *args: Any) -> None:
    def tarefa() -> None:
        try:
            func(*args)
        except Exception as erro:  # o estado do caso já registra a falha
            log.warning("caso terminou com %s: %s", type(erro).__name__, str(erro)[:200])
    _executor.submit(tarefa)


def _exigir_llm() -> None:
    if not settings.has_openai_key:
        raise HTTPException(503, "OPENAI_API_KEY não configurada no .env; os agentes LLM estão indisponíveis.")


# ---- leitura -------------------------------------------------------------------------
@app.get("/saude")
def saude() -> dict[str, Any]:
    bancos = db.ping()
    gasto = None
    if bancos.get("registro"):
        try:
            gasto = orquestrador().registro.gasto_total()
        except Exception:
            gasto = None
    return {"status": "ok" if all(bancos.values()) else "degradado", "bancos": bancos,
            "llm_configurado": settings.has_openai_key, "modelo": settings.openai_model,
            "modelo_guardrail": settings.guardrail_model, "embeddings": settings.embedding_model,
            "orcamento_usd": settings.budget_usd, "gasto_estimado_usd": gasto,
            "dados": "Olist 2016–2018 (histórico; casos de pedido são simulações)"}


@app.get("/agentes")
def agentes(_: str = Depends(usuario)) -> list[dict[str, Any]]:
    return catalogo()


@app.get("/engenharia")
def engenharia(_: str = Depends(usuario)) -> dict[str, Any]:
    """QA, Sec e Dev: rodadas, propostas, branches e o placar do red team calculado agora (sem custo)."""
    from .painel_engenharia import panorama
    return panorama(orquestrador().registro)


@app.get("/avaliacoes")
def avaliacoes(nota_max: int = Query(3, ge=1, le=3), uf: str | None = None, busca: str | None = None,
               pagina: int = Query(0, ge=0), _: str = Depends(usuario)) -> list[dict[str, Any]]:
    linhas = orquestrador().dados.avaliacoes_negativas(limite=30, nota_max=nota_max, uf=uf, busca=busca, pagina=pagina)
    registro = orquestrador().registro
    for linha in linhas:
        caso = registro.caso_aberto("avaliacao", linha["review_id"])
        linha["caso_id"] = caso["id"] if caso else None
    return linhas


@app.get("/pedidos/em-risco")
def pedidos_em_risco(_: str = Depends(usuario)) -> list[dict[str, Any]]:
    orq = orquestrador()
    linhas = orq.dados.candidatos_risco(limite=30)
    for linha in linhas:
        caso = orq.registro.caso_aberto("pedido", linha["order_id"])
        linha["caso_id"] = caso["id"] if caso else None
        linha["risco"] = caso["risco"] if caso else None
        linha.pop("atrasado", None)
        linha.pop("atraso_dias", None)  # o desfecho só aparece depois que o caso é tratado
    return linhas


@app.get("/indicadores")
def indicadores(uf: str | None = None, _: str = Depends(usuario)) -> dict[str, Any]:
    dados = orquestrador().dados
    try:
        return {"geral": dados.indicadores(uf=uf), "notas_por_atraso": dados.notas_por_atraso(uf=uf),
                "piores_ufs": dados.ranking("uf_cliente", "taxa_atraso", top=8),
                "origem_atraso": dados.origem_atraso(uf=uf)}
    except ParametroInvalido as erro:
        raise HTTPException(422, str(erro)) from erro


@app.get("/casos")
def casos(tipo: str | None = None, rodada: str | None = None, conversa: str | None = None,
          _: str = Depends(usuario)) -> list[dict[str, Any]]:
    return orquestrador().registro.listar_casos(limite=200, tipo=tipo, rodada_id=rodada, conversa_id=conversa)


# ---- conversas com o Executivo: sessão na tela, memória entre sessões -------------------------
@app.get("/conversas/memoria")
def memoria_do_executivo(quem: str = Depends(usuario)) -> list[dict[str, Any]]:
    return orquestrador().registro.listar_memorias(quem, limite=20)


@app.post("/conversas/{conversa_id}/encerrar")
def encerrar_conversa(conversa_id: str, quem: str = Depends(usuario)) -> dict[str, Any]:
    try:
        return {"conversa": orquestrador().encerrar_conversa(conversa_id, quem)}
    except CasoRecusado as erro:
        raise HTTPException(404, str(erro)) from erro


@app.post("/conversas/{conversa_id}/esquecer")
def esquecer_conversa(conversa_id: str, quem: str = Depends(usuario)) -> dict[str, Any]:
    registro = orquestrador().registro
    conversa = registro.obter_conversa(conversa_id)
    if not conversa or conversa["usuario"] != quem:
        raise HTTPException(404, "Conversa inexistente.")
    return {"conversa": registro.esquecer_conversa(conversa_id) or registro.obter_conversa(conversa_id)}


@app.get("/casos/{caso_id}")
def caso(caso_id: str, _: str = Depends(usuario)) -> dict[str, Any]:
    registro = orquestrador().registro
    encontrado = registro.obter_caso(caso_id)
    if not encontrado:
        raise HTTPException(404, "Caso não encontrado.")
    return {"caso": encontrado, "execucoes": registro.listar_execucoes(caso_id),
            "contatos": registro.contatos(caso_id=caso_id),
            "aprovacoes": registro.listar_aprovacoes(caso_id=caso_id),
            "solicitacoes": registro.listar_solicitacoes(caso_id),
            "respostas": registro.listar_respostas(caso_id),
            "rodada": registro.obter_rodada(encontrado["rodada_id"]) if encontrado.get("rodada_id") else None}


@app.get("/casos/{caso_id}/eventos")
def eventos(caso_id: str, apos: int = Query(0, ge=0), _: str = Depends(usuario)) -> dict[str, Any]:
    lista = orquestrador().registro.listar_eventos(caso_id, apos)
    return {"eventos": lista, "proximo": lista[-1]["seq"] if lista else apos}


# ---- ações ---------------------------------------------------------------------------
class NovoCasoAvaliacao(BaseModel):
    review_id: str = Field(min_length=8, max_length=64)


class NovoCasoPedido(BaseModel):
    order_id: str = Field(min_length=8, max_length=64)


class NovaPergunta(BaseModel):
    pergunta: str = Field(min_length=2, max_length=600)
    conversa: str | None = Field(None, max_length=40)  # conversa aberta na tela (continuação e memória)


class NovoResumo(BaseModel):
    conversa: str | None = Field(None, max_length=40)


class Decisao(BaseModel):
    aprovar: bool
    nota: str | None = Field(default=None, max_length=500)
    mensagens: dict[str, str] | None = None  # parte → texto editado pela pessoa (cliente, seller)


class Repasse(BaseModel):
    para: str = Field(min_length=2, max_length=40)
    nota: str | None = Field(default=None, max_length=500)


class Anotacao(BaseModel):
    texto: str = Field(min_length=2, max_length=1000)


@app.post("/casos/avaliacao", status_code=202)
def novo_caso_avaliacao(corpo: NovoCasoAvaliacao, quem: str = Depends(usuario)) -> dict[str, Any]:
    _exigir_llm()
    orq = orquestrador()
    try:
        caso, novo = orq.receber_avaliacao(corpo.review_id, quem)
    except CasoRecusado as erro:
        raise HTTPException(422, str(erro)) from erro
    if novo:
        fila().acordar()
    return {"caso": caso, "novo": novo}


@app.post("/casos/pedido", status_code=202)
def novo_caso_pedido(corpo: NovoCasoPedido, quem: str = Depends(usuario)) -> dict[str, Any]:
    _exigir_llm()
    orq = orquestrador()
    try:
        caso, novo = orq.receber_pedido(corpo.order_id, quem)
    except CasoRecusado as erro:
        raise HTTPException(422, str(erro)) from erro
    if novo and caso["status"] == "recebido":
        fila().acordar()
    return {"caso": caso, "novo": novo}


@app.post("/casos/{caso_id}/transporte", status_code=202)
def etapa_transporte(caso_id: str, quem: str = Depends(usuario)) -> dict[str, Any]:
    _exigir_llm()
    orq = orquestrador()
    caso_atual = orq.registro.obter_caso(caso_id)
    if not caso_atual or caso_atual["tipo"] != "pedido" or caso_atual["etapa"] != "postagem_tratada":
        raise HTTPException(409, "O caso precisa ser de pedido e estar com a etapa de postagem tratada.")
    if caso_atual["status"] == "aguardando_humano":
        raise HTTPException(409, "Há uma decisão humana pendente neste caso.")
    orq.registro.emitir(caso_id, "humano:" + quem, "humano.avancou_simulacao", {"etapa": "transporte"})
    _em_segundo_plano(orq.executar_transporte, caso_id)
    return {"caso": orq.registro.obter_caso(caso_id)}


@app.post("/casos/pergunta", status_code=202)
def nova_pergunta(corpo: NovaPergunta, quem: str = Depends(usuario)) -> dict[str, Any]:
    _exigir_llm()
    orq = orquestrador()
    caso_novo = orq.abrir_pergunta(corpo.pergunta, quem, corpo.conversa)
    _em_segundo_plano(orq.executar_pergunta, caso_novo["id"], corpo.pergunta)
    return {"caso": caso_novo}


@app.post("/casos/resumo", status_code=202)
def novo_resumo(corpo: NovoResumo | None = None, quem: str = Depends(usuario)) -> dict[str, Any]:
    _exigir_llm()
    orq = orquestrador()
    caso_novo = orq.abrir_resumo(quem, corpo.conversa if corpo else None)
    _em_segundo_plano(orq.executar_resumo, caso_novo["id"])
    return {"caso": caso_novo}


@app.get("/aprovacoes")
def aprovacoes(status: str | None = "pendente", _: str = Depends(usuario)) -> list[dict[str, Any]]:
    return orquestrador().registro.listar_aprovacoes(status=status or None, so_operacao=True)


@app.post("/aprovacoes/{aprovacao_id}")
def decidir(aprovacao_id: int, corpo: Decisao, quem: str = Depends(usuario)) -> dict[str, Any]:
    try:
        return orquestrador().decidir(aprovacao_id, corpo.aprovar, quem, corpo.nota, corpo.mensagens)
    except CasoRecusado as erro:
        raise HTTPException(409, str(erro)) from erro


@app.post("/aprovacoes/{aprovacao_id}/repassar")
def repassar(aprovacao_id: int, corpo: Repasse, quem: str = Depends(usuario)) -> dict[str, Any]:
    try:
        return orquestrador().repassar(aprovacao_id, corpo.para, quem, corpo.nota)
    except CasoRecusado as erro:
        raise HTTPException(409, str(erro)) from erro


@app.post("/casos/{caso_id}/notas", status_code=201)
def anotar(caso_id: str, corpo: Anotacao, quem: str = Depends(usuario)) -> dict[str, Any]:
    try:
        return orquestrador().anotar(caso_id, quem, corpo.texto)
    except CasoRecusado as erro:
        raise HTTPException(404, str(erro)) from erro


@app.get("/casos/{caso_id}/ficha")
def ficha(caso_id: str, _: str = Depends(usuario)) -> dict[str, Any]:
    return orquestrador().ficha_operacional(caso_id)


@app.get("/operacao/resumo")
def resumo_operacao(horas: int | None = Query(None, ge=1, le=24 * 365), rodada: str | None = None,
                    _: str = Depends(usuario)) -> dict[str, Any]:
    desde = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=horas) if horas else None
    return orquestrador().resumo_operacao(desde, rodada)


@app.get("/operacao/atividade")
def atividade(limite: int = Query(40, ge=1, le=100), _: str = Depends(usuario)) -> list[dict[str, Any]]:
    return orquestrador().atividade(limite)


@app.get("/operacao/decisoes")
def decisoes(_: str = Depends(usuario)) -> list[dict[str, Any]]:
    return orquestrador().decisoes_pendentes()


@app.get("/custos")
def custos(_: str = Depends(usuario)) -> dict[str, Any]:
    registro = orquestrador().registro
    execucoes = registro.listar_execucoes()
    por_agente: dict[str, dict[str, float]] = {}
    for e in execucoes:
        item = por_agente.setdefault(e["agente"], {"execucoes": 0, "custo_usd": 0.0, "tokens": 0})
        item["execucoes"] += 1
        item["custo_usd"] = round(item["custo_usd"] + float(e["custo_usd"]), 6)
        item["tokens"] += int(e["tokens_entrada"]) + int(e["tokens_saida"])
    return {"orcamento_usd": settings.budget_usd, "gasto_estimado_usd": registro.gasto_total(),
            "por_agente": por_agente, "execucoes": len(execucoes)}


# ---- reprodução simulada de eventos históricos ----------------------------------------
class NovaRodada(BaseModel):
    inicio_simulado: datetime = Field(description="Onde o relógio simulado começa (dentro de 2016–2018).")
    limite: int = Field(default=5, ge=1, le=20)
    intervalo_s: int = Field(default=4, ge=0, le=120)


def _rodada_ou_erro(acao: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return acao()
    except RodadaInvalida as erro:
        raise HTTPException(409, str(erro)) from erro


@app.get("/fila")
def estado_da_fila(_: str = Depends(usuario)) -> dict[str, Any]:
    return fila().estado()


@app.get("/reproducao/rodadas")
def rodadas(_: str = Depends(usuario)) -> dict[str, Any]:
    rep = reprodutor()
    return {"rodadas": rep.registro.listar_rodadas(limite=20), "ativa": rep.ativa(),
            "aviso": "Reprodução simulada de eventos históricos (2016–2018). Nada disto acontece em tempo real."}


@app.post("/reproducao/rodadas", status_code=201)
def iniciar_rodada(corpo: NovaRodada, quem: str = Depends(usuario)) -> dict[str, Any]:
    _exigir_llm()
    rep = reprodutor()
    inicio = corpo.inicio_simulado.replace(tzinfo=None)
    return _rodada_ou_erro(lambda: rep.iniciar(inicio, quem, corpo.limite, corpo.intervalo_s))


@app.get("/reproducao/rodadas/{rodada_id}")
def rodada(rodada_id: str, _: str = Depends(usuario)) -> dict[str, Any]:
    rep = reprodutor()
    encontrada = rep.registro.obter_rodada(rodada_id)
    if not encontrada:
        raise HTTPException(404, "Rodada não encontrada.")
    return {"rodada": encontrada, "casos": rep.registro.listar_casos(limite=50, rodada_id=rodada_id)}


@app.post("/reproducao/rodadas/{rodada_id}/pausar")
def pausar_rodada(rodada_id: str, _: str = Depends(usuario)) -> dict[str, Any]:
    return _rodada_ou_erro(lambda: reprodutor().pausar(rodada_id))


@app.post("/reproducao/rodadas/{rodada_id}/retomar")
def retomar_rodada(rodada_id: str, _: str = Depends(usuario)) -> dict[str, Any]:
    _exigir_llm()
    return _rodada_ou_erro(lambda: reprodutor().retomar(rodada_id))


@app.post("/reproducao/rodadas/{rodada_id}/parar")
def parar_rodada(rodada_id: str, _: str = Depends(usuario)) -> dict[str, Any]:
    return _rodada_ou_erro(lambda: reprodutor().parar(rodada_id))
