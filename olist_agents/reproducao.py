"""Reprodução simulada de eventos históricos (caixa de entrada do Agente Executivo).

Fatos do histórico Olist (2016–2018) "chegam" em ordem cronológica, em um relógio simulado,
e cada um vira um caso que passa pela triagem do Agente Executivo. NADA disto acontece em
tempo real: cada caso guarda a data do fato no histórico (`data_historica`) e a data em que
foi processado (`criado_em`), e todo evento de chegada traz o rótulo de simulação.

Controles: uma rodada ativa por vez, limite de casos tratados pelo Executivo por rodada (1–20; os fechados pela regra não contam), pausa/retomada,
parada manual, parada automática por orçamento. O `passo()` é síncrono e testável; o
trabalhador em thread só repete `passo()` com intervalo.

Com uma fila (`olist_agents/fila.py`), o `passo()` só faz o fato CHEGAR: o caso entra na fila e os
trabalhadores o atendem em paralelo, enquanto os próximos fatos continuam chegando. Com intervalo 0,
todos os fatos da rodada chegam juntos. Sem fila (testes), o caso é atendido ali mesmo, um por vez.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import Any

from .config import settings
from .fluxos import CasoRecusado, Orquestrador
from .runtime import OrcamentoEsgotado

log = logging.getLogger("olist_agents")
ATIVAS = ("rodando", "pausada")
LIMITE_MAXIMO = 20


class RodadaInvalida(ValueError):
    """Pedido de controle de rodada fora das regras (mensagem segura para a API)."""


class ReprodutorHistorico:
    def __init__(self, orq: Orquestrador, fila: Any = None) -> None:
        self.orq = orq
        self.fila = fila
        self.registro = orq.registro
        self.dados = orq.dados
        self._lock = threading.Lock()
        self._parar: dict[str, threading.Event] = {}

    # ---- controle ------------------------------------------------------------------
    def recuperar(self) -> None:
        """Ao subir a API, rodadas que ficaram 'rodando' sem trabalhador são interrompidas."""
        for r in self.registro.listar_rodadas(limite=50):
            if r["status"] == "rodando" and r["id"] not in self._parar:
                self.registro.atualizar_rodada(r["id"], status="interrompida",
                                               motivo_fim="a API reiniciou durante a rodada")

    def ativa(self) -> dict[str, Any] | None:
        return next((r for r in self.registro.listar_rodadas(limite=20) if r["status"] in ATIVAS), None)

    def iniciar(self, inicio_simulado: datetime, usuario: str, limite: int = 5, intervalo_s: int = 4,
                automatico: bool = True) -> dict[str, Any]:
        if not 1 <= limite <= LIMITE_MAXIMO:
            raise RodadaInvalida(f"O limite por rodada é de 1 a {LIMITE_MAXIMO} casos.")
        if not 0 <= intervalo_s <= 120:
            raise RodadaInvalida("O intervalo entre chegadas é de 0 a 120 segundos.")
        if not (datetime(2016, 9, 1) <= inicio_simulado <= datetime(2018, 10, 31)):
            raise RodadaInvalida("O relógio simulado precisa começar dentro do histórico (09/2016 a 10/2018).")
        with self._lock:
            if self.ativa():
                raise RodadaInvalida("Já existe uma rodada ativa; pause ou pare antes de iniciar outra.")
            rodada = self.registro.criar_rodada(inicio_simulado=inicio_simulado, relogio=inicio_simulado,
                                                limite=limite, intervalo_s=intervalo_s, status="rodando",
                                                criada_por=usuario)
        if automatico:
            self._iniciar_trabalhador(rodada["id"])
        return rodada

    def pausar(self, rodada_id: str) -> dict[str, Any]:
        rodada = self._exigir(rodada_id, ("rodando",))
        self._sinalizar(rodada_id)
        return self.registro.atualizar_rodada(rodada["id"], status="pausada")

    def retomar(self, rodada_id: str, automatico: bool = True) -> dict[str, Any]:
        self._exigir(rodada_id, ("pausada",))
        rodada = self.registro.atualizar_rodada(rodada_id, status="rodando")
        if automatico:
            self._iniciar_trabalhador(rodada_id)
        return rodada

    def parar(self, rodada_id: str) -> dict[str, Any]:
        self._exigir(rodada_id, ATIVAS)
        self._sinalizar(rodada_id)
        return self.registro.atualizar_rodada(rodada_id, status="interrompida", motivo_fim="parada manual")

    def _exigir(self, rodada_id: str, status: tuple[str, ...]) -> dict[str, Any]:
        rodada = self.registro.obter_rodada(rodada_id)
        if not rodada:
            raise RodadaInvalida("Rodada não encontrada.")
        if rodada["status"] not in status:
            raise RodadaInvalida(f"A rodada está {rodada['status']}; ação indisponível.")
        return rodada

    def _sinalizar(self, rodada_id: str) -> None:
        evento = self._parar.get(rodada_id)
        if evento:
            evento.set()

    # ---- trabalho --------------------------------------------------------------------
    def _iniciar_trabalhador(self, rodada_id: str) -> None:
        parar = threading.Event()
        self._parar[rodada_id] = parar

        def trabalhar() -> None:
            try:
                while not parar.is_set() and self.passo(rodada_id):
                    rodada = self.registro.obter_rodada(rodada_id)
                    if parar.wait(rodada["intervalo_s"]):
                        break
            except Exception as erro:  # nunca deixa a rodada "rodando" sem trabalhador
                log.exception("rodada %s falhou", rodada_id)
                self.registro.atualizar_rodada(rodada_id, status="interrompida",
                                               motivo_fim=f"falha técnica: {type(erro).__name__}")
            finally:
                self._parar.pop(rodada_id, None)

        threading.Thread(target=trabalhar, name=f"reproducao-{rodada_id}", daemon=True).start()

    def passo(self, rodada_id: str) -> bool:
        """Traz o próximo fato do histórico e o entrega ao Executivo. True = há mais a fazer."""
        rodada = self.registro.obter_rodada(rodada_id)
        if not rodada or rodada["status"] != "rodando":
            return False
        if rodada["processados"] >= rodada["limite"]:
            self.registro.atualizar_rodada(rodada_id, status="concluida",
                                           motivo_fim=f"limite de {rodada['limite']} casos atingido")
            return False
        if self.registro.gasto_total() >= settings.budget_usd:
            self.registro.atualizar_rodada(rodada_id, status="interrompida", motivo_fim="orçamento esgotado")
            return False
        relogio, cursor = rodada["relogio"], rodada.get("cursor_ref") or ""
        for evento in self.dados.eventos_historicos(relogio, cursor, limite=20):
            relogio, cursor = evento["momento"], evento["referencia"]
            receber = self.orq.receber_avaliacao if evento["tipo"] == "avaliacao" else self.orq.receber_pedido
            try:
                caso, novo = receber(evento["referencia"], rodada["criada_por"], origem="reproducao_historica",
                                     rodada_id=rodada_id)
            except CasoRecusado:
                continue
            if not novo:
                continue  # já virou caso antes: a reprodução não duplica
            if caso["status"] != "recebido":
                # fechado pela regra na entrada (ex.: risco baixo): aparece na rodada, mas não usa agentes
                self.registro.atualizar_rodada(rodada_id, relogio=relogio, cursor_ref=cursor)
                continue
            self.registro.atualizar_rodada(rodada_id, relogio=relogio, cursor_ref=cursor,
                                           processados=rodada["processados"] + 1)
            if self.fila is not None:
                self.fila.acordar()  # entrou na fila; os trabalhadores atendem em paralelo
                atual = self.registro.obter_rodada(rodada_id)
                if atual["processados"] >= atual["limite"]:
                    self.registro.atualizar_rodada(rodada_id, status="concluida",
                                                   motivo_fim=f"chegaram os {atual['limite']} casos")
                    return False
                return atual["status"] == "rodando"
            try:
                self.orq.processar_caso(caso["id"])
            except OrcamentoEsgotado:
                self.registro.atualizar_rodada(rodada_id, status="interrompida", motivo_fim="orçamento esgotado")
                return False
            except Exception as erro:  # o estado do caso já registra a falha; a rodada segue
                log.warning("caso %s terminou com %s", caso["id"], type(erro).__name__)
            atual = self.registro.obter_rodada(rodada_id)
            if atual["processados"] >= atual["limite"]:
                self.registro.atualizar_rodada(rodada_id, status="concluida",
                                               motivo_fim=f"limite de {atual['limite']} casos atingido")
                return False
            return atual["status"] == "rodando"
        self.registro.atualizar_rodada(rodada_id, relogio=relogio, cursor_ref=cursor or None)
        if relogio == rodada["relogio"] and cursor == (rodada.get("cursor_ref") or ""):
            self.registro.atualizar_rodada(rodada_id, status="concluida", motivo_fim="fim do histórico")
            return False
        return True  # só havia fatos já tratados nesta janela; continua do novo cursor
