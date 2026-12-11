"""Fila de casos: vários casos atendidos ao mesmo tempo, sem nenhuma pessoa puxando a fila.

Um caso que chega fica com status `recebido`. Trabalhadores automáticos (threads; quantos, em
FIAP_TRABALHADORES) repetem sempre o mesmo ciclo:

  1. se há caso esperando triagem, o Executivo tria (natureza, prioridade, especialista) — triar
     tudo o que chegou vem antes de investigar, para a fila saber o que é urgente;
  2. senão, pegam o caso triado mais urgente (prioridade definida pelo Executivo) e rodam a
     investigação: especialista(s) e decisão final do Executivo.

A reserva é atômica no banco (`FOR UPDATE SKIP LOCKED`): dois trabalhadores nunca pegam o mesmo
caso. Antes de pegar um caso, o trabalhador reserva uma parte do orçamento
(FIAP_RESERVA_POR_CASO_USD); se o gasto mais as reservas passar do limite, a fila espera em vez de
estourar o orçamento com vários casos em paralelo.

Se a API reinicia, `recuperar()` devolve à fila os casos que estavam só reservados ou em triagem,
e marca como falha técnica os que estavam no meio da investigação (podem ser abertos de novo).
"""
from __future__ import annotations

import logging
import threading
from typing import Any

from .config import settings
from .fluxos import BACKEND, REGRA
from .registro import EM_INVESTIGACAO, TIPOS_DA_FILA

log = logging.getLogger("olist_agents")


class FilaDeCasos:
    def __init__(self, orq: Any, trabalhadores: int | None = None, reserva_usd: float | None = None) -> None:
        self.orq = orq
        self.registro = orq.registro
        self.trabalhadores = max(1, trabalhadores or settings.trabalhadores)
        self.reserva_usd = settings.reserva_por_caso_usd if reserva_usd is None else reserva_usd
        self._lock = threading.Lock()
        self._acordar = threading.Event()
        self._parar = threading.Event()
        self._ativos: dict[str, str] = {}  # caso_id -> "triagem" | "investigacao"
        self._threads: list[threading.Thread] = []
        self.sem_orcamento = False

    # ---- ciclo de vida ----------------------------------------------------------------------
    def iniciar(self) -> None:
        if self._threads:
            return
        self.recuperar()
        for n in range(self.trabalhadores):
            t = threading.Thread(target=self._trabalhar, name=f"fila-{n + 1}", daemon=True)
            t.start()
            self._threads.append(t)

    def parar(self) -> None:
        self._parar.set()
        self._acordar.set()

    def acordar(self) -> None:
        """Chegou caso novo: avisa os trabalhadores parados (sem isso, eles olham a fila a cada 2 s)."""
        self._acordar.set()

    def _trabalhar(self) -> None:
        while not self._parar.is_set():
            try:
                trabalhou = self.executar_um()
            except Exception:  # um erro inesperado não derruba o trabalhador
                log.exception("trabalhador da fila falhou")
                trabalhou = False
            if not trabalhou:
                self._acordar.wait(2.0)
                self._acordar.clear()

    # ---- um ciclo -----------------------------------------------------------------------------
    def executar_um(self) -> bool:
        """Pega UM caso (triagem antes de investigação) e o atende. False = nada a fazer agora."""
        with self._lock:
            ocupado = len(self._ativos) * self.reserva_usd
            if self.registro.gasto_total() + ocupado + self.reserva_usd > settings.budget_usd:
                self.sem_orcamento = True
                return False
            self.sem_orcamento = False
            etapa, caso = "triagem", self.orq.proximo_para_triagem()
            if not caso:
                etapa, caso = "investigacao", self.orq.proximo_para_investigacao()
            if not caso:
                return False
            self._ativos[caso["id"]] = etapa
        try:
            (self.orq.triar if etapa == "triagem" else self.orq.investigar)(caso)
        except Exception as erro:  # o estado do caso já registra bloqueio, falha ou escalonamento
            log.warning("caso %s (%s) terminou com %s", caso["id"], etapa, type(erro).__name__)
        finally:
            with self._lock:
                self._ativos.pop(caso["id"], None)
            self._acordar.set()  # uma triagem concluída libera trabalho de investigação
        return True

    # ---- retomada após reinício ------------------------------------------------------------------
    def recuperar(self) -> None:
        for caso in self.registro.listar_casos(limite=500):
            if caso["tipo"] not in TIPOS_DA_FILA or caso["id"] in self._ativos:
                continue
            if caso["status"] == "em_triagem":
                self.registro.atualizar_caso(caso["id"], status="recebido", etapa="recebido")
                self.registro.emitir(caso["id"], BACKEND, "fila.retomado",
                                     {"motivo": "a API reiniciou durante a triagem; o caso voltou para a fila"})
            elif caso["status"] == "delegado" and caso["etapa"] == "saindo_da_fila":
                self.registro.atualizar_caso(caso["id"], etapa="na_fila")
                self.registro.emitir(caso["id"], BACKEND, "fila.retomado",
                                     {"motivo": "a API reiniciou antes da investigação; o caso voltou para a fila"})
            elif caso["status"] in EM_INVESTIGACAO and caso["etapa"] != "na_fila":
                motivo = "a API reiniciou no meio da investigação"
                self.registro.atualizar_caso(caso["id"], status="falhou", resultado={"erro": motivo})
                self.registro.emitir(caso["id"], REGRA, "caso.falhou", {
                    "motivo": motivo,
                    "orientacao": "falha técnica, não é decisão de negócio; o caso pode ser aberto de novo"})

    # ---- retrato para a tela ------------------------------------------------------------------------
    def estado(self) -> dict[str, Any]:
        with self._lock:
            ativos = len(self._ativos)
        return {**self.registro.retrato_da_fila(), "trabalhadores": self.trabalhadores, "trabalhando": ativos,
                "ligada": bool(self._threads) and not self._parar.is_set(),
                "orcamento_reservado_usd": round(ativos * self.reserva_usd, 4),
                "sem_orcamento": self.sem_orcamento}
