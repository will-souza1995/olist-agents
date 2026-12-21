"""Registro de casos — a memória da solução (relatório, Seção 8).

Guarda, para cada caso: a linha do tempo append-only (agentes, ferramentas,
guardrails, pessoas), as execuções de LLM com tokens e custo, os contatos simulados
e a fila de aprovação humana. Duas implementações com a mesma interface:
`RegistroPostgres` (olist_ops) e `RegistroMemoria` (testes e modo offline).
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from . import db


def agora() -> datetime:
    return datetime.now(timezone.utc)


def novo_id(prefixo: str) -> str:
    return f"{prefixo}-{uuid.uuid4().hex[:10]}"


def _json(valor: Any) -> str:
    return json.dumps(valor, ensure_ascii=False, default=str)


TIPOS_DA_FILA = ("avaliacao", "pedido")
# Casos abertos por experimentos e avaliações (evals/): ficam registrados e medidos, mas não entram
# na fila de decisões da operação, que é só do que aconteceu de verdade.
CRIADORES_DE_TESTE = ("avaliacao-automatica",)
ORDEM_PRIORIDADE = {"alta": 0, "media": 1, "baixa": 2}
EM_INVESTIGACAO = ("delegado", "em_investigacao", "em_avaliacao")


def _retrato(estados: list[tuple[str, str | None]]) -> dict[str, int]:
    """Conta os casos por etapa da fila (os encerrados não entram)."""
    r = {"aguardando_triagem": 0, "em_triagem": 0, "aguardando_investigacao": 0, "em_investigacao": 0}
    for status, etapa in estados:
        if status == "recebido":
            r["aguardando_triagem"] += 1
        elif status == "em_triagem":
            r["em_triagem"] += 1
        elif status == "delegado" and etapa == "na_fila":
            r["aguardando_investigacao"] += 1
        elif status in EM_INVESTIGACAO:
            r["em_investigacao"] += 1
    return r


class RegistroMemoria:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.casos: dict[str, dict[str, Any]] = {}
        self.eventos: dict[str, list[dict[str, Any]]] = {}
        self.execucoes: dict[str, dict[str, Any]] = {}
        self.contatos_: list[dict[str, Any]] = []
        self.aprovacoes_: list[dict[str, Any]] = []
        self.solicitacoes_: dict[str, dict[str, Any]] = {}
        self.respostas_: list[dict[str, Any]] = []
        self.rodadas_: dict[str, dict[str, Any]] = {}
        self.conversas_: dict[str, dict[str, Any]] = {}

    # casos
    def criar_caso(self, tipo: str, titulo: str, criado_por: str, referencia: str | None = None,
                   etapa: str | None = None, risco: str | None = None, status: str = "aberto",
                   origem: str = "manual", data_historica: datetime | None = None,
                   rodada_id: str | None = None, conversa_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            caso = {"id": novo_id("caso"), "tipo": tipo, "referencia": referencia, "titulo": titulo,
                    "status": status, "etapa": etapa, "risco": risco, "criado_por": criado_por,
                    "criado_em": agora(), "atualizado_em": agora(), "resultado": None, "origem": origem,
                    "data_historica": data_historica, "rodada_id": rodada_id, "conversa_id": conversa_id,
                    "prioridade": None,
                    "natureza": None, "responsavel_atual": None, "versao": 1}
            self.casos[caso["id"]] = caso
            self.eventos[caso["id"]] = []
            return dict(caso)

    def atualizar_caso(self, caso_id: str, **campos: Any) -> dict[str, Any]:
        with self._lock:
            caso = self.casos[caso_id]
            caso.update(campos, atualizado_em=agora(), versao=caso.get("versao", 1) + 1)
            return dict(caso)

    def obter_caso(self, caso_id: str) -> dict[str, Any] | None:
        caso = self.casos.get(caso_id)
        return dict(caso) if caso else None

    def caso_aberto(self, tipo: str, referencia: str) -> dict[str, Any] | None:
        for caso in self.casos.values():
            if caso["tipo"] == tipo and caso["referencia"] == referencia and caso["status"] != "falhou":
                return dict(caso)
        return None

    def reservar_caso(self, de_status: str, para_status: str, para_etapa: str, etapa: str | None = None,
                      caso_id: str | None = None, por_prioridade: bool = False) -> dict[str, Any] | None:
        """Tira UM caso da fila e o marca como "em atendimento" numa só operação (dois trabalhadores
        nunca pegam o mesmo caso). Ordem: prioridade do Executivo (se pedida) e, depois, chegada."""
        with self._lock:
            candidatos = [c for c in self.casos.values()
                          if c["status"] == de_status and c["tipo"] in TIPOS_DA_FILA
                          and (etapa is None or c["etapa"] == etapa) and (caso_id is None or c["id"] == caso_id)]
            if not candidatos:
                return None
            chave = (lambda c: (ORDEM_PRIORIDADE.get(c.get("prioridade"), 3), c["criado_em"])) if por_prioridade                 else (lambda c: c["criado_em"])
            escolhido = min(candidatos, key=chave)
            return self.atualizar_caso(escolhido["id"], status=para_status, etapa=para_etapa)

    def retrato_da_fila(self) -> dict[str, int]:
        return _retrato([(c["status"], c["etapa"]) for c in self.casos.values() if c["tipo"] in TIPOS_DA_FILA])

    def listar_casos(self, limite: int = 100, tipo: str | None = None, rodada_id: str | None = None,
                     conversa_id: str | None = None, referencia: str | None = None) -> list[dict[str, Any]]:
        casos = [c for c in self.casos.values()
                 if (not tipo or c["tipo"] == tipo) and (not rodada_id or c.get("rodada_id") == rodada_id)
                 and (not conversa_id or c.get("conversa_id") == conversa_id)
                 and (not referencia or c.get("referencia") == referencia)]
        return [dict(c) for c in sorted(casos, key=lambda c: c["criado_em"], reverse=True)[:limite]]

    # conversas com o Executivo (memória entre conversas)
    def criar_conversa(self, usuario: str) -> dict[str, Any]:
        with self._lock:
            conversa = {"id": novo_id("conv"), "usuario": usuario, "criada_em": agora(), "encerrada_em": None,
                        "esquecida_em": None, "memoria": None}
            self.conversas_[conversa["id"]] = conversa
            return dict(conversa)

    def obter_conversa(self, conversa_id: str) -> dict[str, Any] | None:
        conversa = self.conversas_.get(conversa_id)
        return dict(conversa) if conversa else None

    def encerrar_conversa(self, conversa_id: str, memoria: list[dict[str, Any]]) -> dict[str, Any] | None:
        with self._lock:
            conversa = self.conversas_.get(conversa_id)
            if not conversa or conversa["encerrada_em"]:
                return None
            conversa.update(encerrada_em=agora(), memoria=json.loads(_json(memoria)))
            return dict(conversa)

    def esquecer_conversa(self, conversa_id: str) -> dict[str, Any] | None:
        with self._lock:
            conversa = self.conversas_.get(conversa_id)
            if not conversa or conversa["esquecida_em"]:
                return None
            conversa["esquecida_em"] = agora()
            return dict(conversa)

    def listar_memorias(self, usuario: str, limite: int = 5) -> list[dict[str, Any]]:
        lista = [c for c in self.conversas_.values() if c["usuario"] == usuario and c["encerrada_em"]
                 and not c["esquecida_em"] and c["memoria"]]
        return [dict(c) for c in sorted(lista, key=lambda c: c["encerrada_em"], reverse=True)[:limite]]

    # eventos
    def emitir(self, caso_id: str, ator: str, tipo: str, dados: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            lista = self.eventos[caso_id]
            dados = json.loads(_json(dados or {}))
            evento = {"seq": len(lista) + 1, "em": agora(), "ator": ator, "tipo": tipo, "dados": dados,
                      "solicitacao_id": dados.get("solicitacao_id"), "execucao_id": dados.get("execucao_id")}
            lista.append(evento)
            return evento

    def listar_eventos(self, caso_id: str, apos: int = 0) -> list[dict[str, Any]]:
        return [e for e in self.eventos.get(caso_id, []) if e["seq"] > apos]

    def eventos_recentes(self, tipos: list[str], limite: int = 40) -> list[dict[str, Any]]:
        todos = [{**e, "caso_id": cid, "titulo": self.casos[cid]["titulo"], "caso_tipo": self.casos[cid]["tipo"],
                  "natureza": self.casos[cid].get("natureza"), "data_historica": self.casos[cid].get("data_historica"),
                  "rodada_id": self.casos[cid].get("rodada_id")}
                 for cid, lista in self.eventos.items() if cid in self.casos for e in lista if e["tipo"] in tipos]
        return sorted(todos, key=lambda e: (e["em"], e["seq"]), reverse=True)[:limite]

    # execuções de LLM
    def iniciar_execucao(self, caso_id: str, agente: str, modelo: str, solicitacao_id: str | None = None,
                         modo: str | None = None) -> str:
        execucao_id = novo_id("exe")
        self.execucoes[execucao_id] = {"id": execucao_id, "caso_id": caso_id, "agente": agente,
                                       "modelo": modelo, "status": "executando", "iniciada_em": agora(),
                                       "solicitacao_id": solicitacao_id, "modo": modo, "tentativa": 1,
                                       "tokens_entrada": 0, "tokens_saida": 0, "chamadas_llm": 0,
                                       "chamadas_ferramenta": 0, "custo_usd": 0.0, "erro": None}
        return execucao_id

    def concluir_execucao(self, execucao_id: str, status: str, **metricas: Any) -> None:
        self.execucoes[execucao_id].update(metricas, status=status, concluida_em=agora())

    def listar_execucoes(self, caso_id: str | None = None) -> list[dict[str, Any]]:
        return [dict(e) for e in self.execucoes.values() if not caso_id or e["caso_id"] == caso_id]

    def gasto_total(self) -> float:
        return round(sum(float(e["custo_usd"]) for e in self.execucoes.values()), 6)

    # contatos simulados
    def registrar_contato(self, caso_id: str, parte: str, referencia: str, mensagem: str) -> None:
        self.contatos_.append({"caso_id": caso_id, "parte": parte, "referencia": referencia,
                               "mensagem": mensagem, "canal": "simulado", "em": agora()})

    def contatos(self, parte: str | None = None, referencia: str | None = None, caso_id: str | None = None,
                 dias: int | None = None) -> list[dict[str, Any]]:
        limite = agora() - timedelta(days=dias) if dias else None
        return [dict(c) for c in self.contatos_
                if (not parte or c["parte"] == parte) and (not referencia or c["referencia"] == referencia)
                and (not caso_id or c["caso_id"] == caso_id) and (not limite or c["em"] >= limite)]

    def compensacoes_do_cliente(self, cliente_id: str) -> list[dict[str, Any]]:
        """Compensações que chegaram ao cliente: contato registrado num caso cuja resposta do J1 tinha oferta."""
        saida = []
        for caso_id in dict.fromkeys(c["caso_id"] for c in self.contatos_
                                     if c["parte"] == "cliente" and c["referencia"] == cliente_id):
            caso = self.casos.get(caso_id) or {}
            ofertas = [float((r["saida"] or {}).get("oferta_valor_brl") or 0)
                       for r in self.respostas_ if r["caso_id"] == caso_id and r["modo"] == "J1"]
            ofertas.append(float(((caso.get("resultado") or {}).get("saida") or {}).get("oferta_valor_brl") or 0))
            if max(ofertas) > 0:
                saida.append({"caso_id": caso_id, "referencia": caso.get("referencia"), "valor_brl": max(ofertas),
                              "data_historica": caso.get("data_historica")})
        return saida

    # supervisão humana
    def criar_aprovacao(self, caso_id: str, responsavel: str, motivo: str, proposta: dict[str, Any]) -> dict[str, Any]:
        aprovacao = {"id": len(self.aprovacoes_) + 1, "caso_id": caso_id, "responsavel": responsavel,
                     "motivo": motivo, "proposta": proposta, "status": "pendente", "criada_em": agora(),
                     "decidida_por": None, "decidida_em": None, "nota": None}
        self.aprovacoes_.append(aprovacao)
        return dict(aprovacao)

    def listar_aprovacoes(self, status: str | None = None, caso_id: str | None = None,
                          so_operacao: bool = False) -> list[dict[str, Any]]:
        def de_teste(a: dict[str, Any]) -> bool:
            return (self.casos.get(a["caso_id"]) or {}).get("criado_por") in CRIADORES_DE_TESTE
        return [dict(a) for a in self.aprovacoes_
                if (not status or a["status"] == status) and (not caso_id or a["caso_id"] == caso_id)
                and not (so_operacao and de_teste(a))]

    def decidir_aprovacao(self, aprovacao_id: int, status: str, por: str, nota: str | None) -> dict[str, Any] | None:
        for a in self.aprovacoes_:
            if a["id"] == aprovacao_id and a["status"] == "pendente":
                a.update(status=status, decidida_por=por, decidida_em=agora(), nota=nota)
                return dict(a)
        return None

    def repassar_aprovacao(self, aprovacao_id: int, responsavel: str) -> dict[str, Any] | None:
        for a in self.aprovacoes_:
            if a["id"] == aprovacao_id and a["status"] == "pendente":
                a["responsavel"] = responsavel
                return dict(a)
        return None

    # AgentRequest (solicitações de delegação)
    def criar_solicitacao(self, caso_id: str, **campos: Any) -> dict[str, Any]:
        with self._lock:
            sol = {"id": novo_id("sol"), "caso_id": caso_id, "status": "criada", "resposta_id": None,
                   "validacao": {}, "modo": None, "execucao_origem_id": None, "criada_em": agora(),
                   "atualizada_em": agora(), **campos}
            self.solicitacoes_[sol["id"]] = sol
            return dict(sol)

    def atualizar_solicitacao(self, solicitacao_id: str, **campos: Any) -> dict[str, Any]:
        with self._lock:
            self.solicitacoes_[solicitacao_id].update(campos, atualizada_em=agora())
            return dict(self.solicitacoes_[solicitacao_id])

    def listar_solicitacoes(self, caso_id: str) -> list[dict[str, Any]]:
        return sorted((dict(s) for s in self.solicitacoes_.values() if s["caso_id"] == caso_id),
                      key=lambda s: (s["criada_em"], s["ordem"]))

    # AgentResponse (append-only)
    def registrar_resposta(self, **campos: Any) -> dict[str, Any]:
        with self._lock:
            resposta = {"id": novo_id("resp"), "criada_em": agora(), **json.loads(_json(campos))}
            self.respostas_.append(resposta)
            return dict(resposta)

    def listar_respostas(self, caso_id: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self.respostas_ if r["caso_id"] == caso_id]

    # rodadas de reprodução histórica
    def criar_rodada(self, **campos: Any) -> dict[str, Any]:
        with self._lock:
            rodada = {"id": novo_id("rod"), "processados": 0, "motivo_fim": None, "cursor_ref": None,
                      "criada_em": agora(), "atualizada_em": agora(), **campos}
            self.rodadas_[rodada["id"]] = rodada
            return dict(rodada)

    def atualizar_rodada(self, rodada_id: str, **campos: Any) -> dict[str, Any]:
        with self._lock:
            self.rodadas_[rodada_id].update(campos, atualizada_em=agora())
            return dict(self.rodadas_[rodada_id])

    def obter_rodada(self, rodada_id: str) -> dict[str, Any] | None:
        rodada = self.rodadas_.get(rodada_id)
        return dict(rodada) if rodada else None

    def listar_rodadas(self, limite: int = 20) -> list[dict[str, Any]]:
        return [dict(r) for r in sorted(self.rodadas_.values(), key=lambda r: r["criada_em"], reverse=True)[:limite]]


class RegistroPostgres(RegistroMemoria):
    """Mesma interface, persistida em olist_ops.agentes (sobrevive a reinícios)."""

    def __init__(self) -> None:  # noqa: D401 - não usa os dicionários da classe base
        self._lock = threading.RLock()

    def criar_caso(self, tipo, titulo, criado_por, referencia=None, etapa=None, risco=None, status="aberto",
                   origem="manual", data_historica=None, rodada_id=None, conversa_id=None):
        with db.registro() as cur:
            cur.execute("""INSERT INTO agentes.casos (id, tipo, referencia, titulo, status, etapa, risco, criado_por,
                                                      origem, data_historica, rodada_id, conversa_id)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *""",
                        (novo_id("caso"), tipo, referencia, titulo, status, etapa, risco, criado_por, origem,
                         data_historica, rodada_id, conversa_id))
            return cur.fetchone()

    def atualizar_caso(self, caso_id, **campos):
        permitidos = {"status", "etapa", "risco", "resultado", "titulo", "prioridade", "natureza", "responsavel_atual"}
        sets, valores = [], []
        for nome, valor in campos.items():
            if nome not in permitidos:
                raise ValueError(f"campo não atualizável: {nome}")
            sets.append(f"{nome} = %s")
            valores.append(_json(valor) if nome == "resultado" else valor)
        with db.registro() as cur:
            cur.execute(f"""UPDATE agentes.casos SET {', '.join(sets)}, atualizado_em = now(), versao = versao + 1
                             WHERE id = %s RETURNING *""",
                        (*valores, caso_id))
            return cur.fetchone()

    def obter_caso(self, caso_id):
        with db.registro() as cur:
            cur.execute("SELECT * FROM agentes.casos WHERE id = %s", (caso_id,))
            return cur.fetchone()

    def caso_aberto(self, tipo, referencia):
        with db.registro() as cur:
            cur.execute("""SELECT * FROM agentes.casos WHERE tipo = %s AND referencia = %s AND status <> 'falhou'
                           ORDER BY criado_em DESC LIMIT 1""", (tipo, referencia))
            return cur.fetchone()

    def reservar_caso(self, de_status, para_status, para_etapa, etapa=None, caso_id=None, por_prioridade=False):
        ordem = ("CASE prioridade WHEN 'alta' THEN 0 WHEN 'media' THEN 1 WHEN 'baixa' THEN 2 ELSE 3 END, "
                 if por_prioridade else "")
        with db.registro() as cur:
            cur.execute(f"""UPDATE agentes.casos SET status = %s, etapa = %s, atualizado_em = now(), versao = versao + 1
                             WHERE id = (SELECT id FROM agentes.casos
                                          WHERE status = %s AND tipo IN ('avaliacao', 'pedido')
                                            AND (%s::text IS NULL OR etapa = %s) AND (%s::text IS NULL OR id = %s)
                                          ORDER BY {ordem}criado_em
                                          FOR UPDATE SKIP LOCKED LIMIT 1)
                         RETURNING *""",
                        (para_status, para_etapa, de_status, etapa, etapa, caso_id, caso_id))
            return cur.fetchone()

    def retrato_da_fila(self):
        with db.registro() as cur:
            cur.execute("""SELECT status, etapa FROM agentes.casos
                            WHERE tipo IN ('avaliacao', 'pedido')
                              AND status IN ('recebido', 'em_triagem', 'delegado', 'em_investigacao', 'em_avaliacao')""")
            return _retrato([(r["status"], r["etapa"]) for r in cur.fetchall()])

    def listar_casos(self, limite=100, tipo=None, rodada_id=None, conversa_id=None, referencia=None):
        with db.registro() as cur:
            cur.execute("""SELECT c.*, coalesce(sum(e.custo_usd), 0) AS custo_usd
                             FROM agentes.casos c LEFT JOIN agentes.execucoes e ON e.caso_id = c.id
                            WHERE (%s::text IS NULL OR c.tipo = %s) AND (%s::text IS NULL OR c.rodada_id = %s)
                              AND (%s::text IS NULL OR c.conversa_id = %s)
                              AND (%s::text IS NULL OR c.referencia = %s)
                            GROUP BY c.id ORDER BY c.criado_em DESC LIMIT %s""",
                        (tipo, tipo, rodada_id, rodada_id, conversa_id, conversa_id, referencia, referencia, limite))
            return cur.fetchall()

    def criar_conversa(self, usuario):
        with db.registro() as cur:
            cur.execute("INSERT INTO agentes.conversas (id, usuario) VALUES (%s, %s) RETURNING *",
                        (novo_id("conv"), usuario))
            return cur.fetchone()

    def obter_conversa(self, conversa_id):
        with db.registro() as cur:
            cur.execute("SELECT * FROM agentes.conversas WHERE id = %s", (conversa_id,))
            return cur.fetchone()

    def encerrar_conversa(self, conversa_id, memoria):
        with db.registro() as cur:
            cur.execute("""UPDATE agentes.conversas SET encerrada_em = now(), memoria = %s::jsonb
                            WHERE id = %s AND encerrada_em IS NULL RETURNING *""", (_json(memoria), conversa_id))
            return cur.fetchone()

    def esquecer_conversa(self, conversa_id):
        with db.registro() as cur:
            cur.execute("""UPDATE agentes.conversas SET esquecida_em = now()
                            WHERE id = %s AND esquecida_em IS NULL RETURNING *""", (conversa_id,))
            return cur.fetchone()

    def listar_memorias(self, usuario, limite=5):
        with db.registro() as cur:
            cur.execute("""SELECT * FROM agentes.conversas
                            WHERE usuario = %s AND encerrada_em IS NOT NULL AND esquecida_em IS NULL
                              AND memoria IS NOT NULL AND jsonb_array_length(memoria) > 0
                            ORDER BY encerrada_em DESC LIMIT %s""", (usuario, limite))
            return cur.fetchall()

    def emitir(self, caso_id, ator, tipo, dados=None):
        with self._lock, db.registro() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (caso_id,))
            dados = dados or {}
            cur.execute("""INSERT INTO agentes.eventos (caso_id, seq, ator, tipo, dados, solicitacao_id, execucao_id)
                           SELECT %s, coalesce(max(seq), 0) + 1, %s, %s, %s::jsonb, %s, %s
                             FROM agentes.eventos WHERE caso_id = %s
                           RETURNING seq, em, ator, tipo, dados, solicitacao_id, execucao_id""",
                        (caso_id, ator, tipo, _json(dados), dados.get("solicitacao_id"), dados.get("execucao_id"),
                         caso_id))
            return cur.fetchone()

    def listar_eventos(self, caso_id, apos=0):
        with db.registro() as cur:
            cur.execute("""SELECT seq, em, ator, tipo, dados, solicitacao_id, execucao_id FROM agentes.eventos
                            WHERE caso_id = %s AND seq > %s ORDER BY seq LIMIT 500""", (caso_id, apos))
            return cur.fetchall()

    def eventos_recentes(self, tipos, limite=40):
        with db.registro() as cur:
            cur.execute("""SELECT e.caso_id, e.seq, e.em, e.ator, e.tipo, e.dados, c.titulo, c.tipo AS caso_tipo, c.natureza,
                                  c.data_historica, c.rodada_id
                             FROM agentes.eventos e JOIN agentes.casos c ON c.id = e.caso_id
                            WHERE e.tipo = ANY(%s) ORDER BY e.em DESC, e.seq DESC LIMIT %s""", (list(tipos), limite))
            return cur.fetchall()

    def iniciar_execucao(self, caso_id, agente, modelo, solicitacao_id=None, modo=None):
        execucao_id = novo_id("exe")
        with db.registro() as cur:
            cur.execute("""INSERT INTO agentes.execucoes (id, caso_id, agente, modelo, status, solicitacao_id, modo)
                           VALUES (%s, %s, %s, %s, 'executando', %s, %s)""",
                        (execucao_id, caso_id, agente, modelo, solicitacao_id, modo))
        return execucao_id

    def concluir_execucao(self, execucao_id, status, **metricas):
        campos = ("tokens_entrada", "tokens_saida", "chamadas_llm", "chamadas_ferramenta", "custo_usd", "erro")
        with db.registro() as cur:
            cur.execute(f"""UPDATE agentes.execucoes SET status = %s, concluida_em = now(),
                                   {', '.join(f'{c} = %s' for c in campos)} WHERE id = %s""",
                        (status, *(metricas.get(c, 0 if c != "erro" else None) for c in campos), execucao_id))

    def listar_execucoes(self, caso_id=None):
        with db.registro() as cur:
            cur.execute("""SELECT * FROM agentes.execucoes WHERE (%s::text IS NULL OR caso_id = %s)
                            ORDER BY iniciada_em""", (caso_id, caso_id))
            return cur.fetchall()

    def gasto_total(self):
        with db.registro() as cur:
            cur.execute("SELECT coalesce(sum(custo_usd), 0) AS total FROM agentes.execucoes")
            return float(cur.fetchone()["total"])

    def registrar_contato(self, caso_id, parte, referencia, mensagem):
        with db.registro() as cur:
            cur.execute("""INSERT INTO agentes.contatos (caso_id, parte, referencia, mensagem)
                           VALUES (%s, %s, %s, %s)""", (caso_id, parte, referencia, mensagem))

    def contatos(self, parte=None, referencia=None, caso_id=None, dias=None):
        with db.registro() as cur:
            cur.execute("""SELECT * FROM agentes.contatos
                            WHERE (%s::text IS NULL OR parte = %s) AND (%s::text IS NULL OR referencia = %s)
                              AND (%s::text IS NULL OR caso_id = %s)
                              AND (%s::int IS NULL OR em >= now() - make_interval(days => %s::int))
                            ORDER BY em""", (parte, parte, referencia, referencia, caso_id, caso_id, dias, dias))
            return cur.fetchall()

    def compensacoes_do_cliente(self, cliente_id):
        with db.registro() as cur:
            cur.execute("""SELECT c.id AS caso_id, c.referencia, c.data_historica,
                                  greatest(coalesce((SELECT max((r.saida->>'oferta_valor_brl')::numeric)
                                                       FROM agentes.respostas r WHERE r.caso_id = c.id AND r.modo = 'J1'), 0),
                                           coalesce((c.resultado->'saida'->>'oferta_valor_brl')::numeric, 0)) AS valor_brl
                             FROM agentes.casos c
                            WHERE c.id IN (SELECT caso_id FROM agentes.contatos WHERE parte = 'cliente' AND referencia = %s)""",
                        (cliente_id,))
            return [{**l, "valor_brl": float(l["valor_brl"])} for l in cur.fetchall() if l["valor_brl"] > 0]

    def criar_aprovacao(self, caso_id, responsavel, motivo, proposta):
        with db.registro() as cur:
            cur.execute("""INSERT INTO agentes.aprovacoes (caso_id, responsavel, motivo, proposta)
                           VALUES (%s, %s, %s, %s::jsonb) RETURNING *""",
                        (caso_id, responsavel, motivo, _json(proposta)))
            return cur.fetchone()

    def listar_aprovacoes(self, status=None, caso_id=None, so_operacao=False):
        with db.registro() as cur:
            cur.execute("""SELECT a.*, c.titulo, c.tipo FROM agentes.aprovacoes a JOIN agentes.casos c ON c.id = a.caso_id
                            WHERE (%s::text IS NULL OR a.status = %s) AND (%s::text IS NULL OR a.caso_id = %s)
                              AND (NOT %s OR c.criado_por <> ALL(%s))
                            ORDER BY a.criada_em DESC""",
                        (status, status, caso_id, caso_id, so_operacao, list(CRIADORES_DE_TESTE)))
            return cur.fetchall()

    def decidir_aprovacao(self, aprovacao_id, status, por, nota):
        with db.registro() as cur:
            cur.execute("""UPDATE agentes.aprovacoes SET status = %s, decidida_por = %s, decidida_em = now(), nota = %s
                            WHERE id = %s AND status = 'pendente' RETURNING *""", (status, por, nota, aprovacao_id))
            return cur.fetchone()

    def repassar_aprovacao(self, aprovacao_id, responsavel):
        with db.registro() as cur:
            cur.execute("""UPDATE agentes.aprovacoes SET responsavel = %s
                            WHERE id = %s AND status = 'pendente' RETURNING *""", (responsavel, aprovacao_id))
            return cur.fetchone()

    # AgentRequest
    _CAMPOS_SOLICITACAO = ("ordem", "solicitante", "destinatario", "modo", "natureza", "prioridade", "objetivo",
                           "pergunta", "justificativa", "execucao_origem_id", "validacao", "status", "resposta_id")

    def criar_solicitacao(self, caso_id, **campos):
        campos.setdefault("status", "criada")
        campos.setdefault("validacao", {})
        nomes = [c for c in self._CAMPOS_SOLICITACAO if c in campos]
        valores = [_json(campos[c]) if c == "validacao" else campos[c] for c in nomes]
        with db.registro() as cur:
            cur.execute(f"""INSERT INTO agentes.solicitacoes (id, caso_id, {', '.join(nomes)})
                            VALUES (%s, %s, {', '.join(['%s'] * len(nomes))}) RETURNING *""",
                        (novo_id("sol"), caso_id, *valores))
            return cur.fetchone()

    def atualizar_solicitacao(self, solicitacao_id, **campos):
        permitidos = {"status", "resposta_id", "validacao", "modo"}
        sets, valores = [], []
        for nome, valor in campos.items():
            if nome not in permitidos:
                raise ValueError(f"campo não atualizável: {nome}")
            sets.append(f"{nome} = %s")
            valores.append(_json(valor) if nome == "validacao" else valor)
        with db.registro() as cur:
            cur.execute(f"""UPDATE agentes.solicitacoes SET {', '.join(sets)}, atualizada_em = now()
                             WHERE id = %s RETURNING *""", (*valores, solicitacao_id))
            return cur.fetchone()

    def listar_solicitacoes(self, caso_id):
        with db.registro() as cur:
            cur.execute("SELECT * FROM agentes.solicitacoes WHERE caso_id = %s ORDER BY criada_em, ordem", (caso_id,))
            return cur.fetchall()

    # AgentResponse (append-only)
    def registrar_resposta(self, **campos):
        with db.registro() as cur:
            cur.execute("""INSERT INTO agentes.respostas (id, caso_id, solicitacao_id, execucao_id, agente, modo,
                                                          saida, evidencias, exige_humano, status_tecnico)
                           VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s) RETURNING *""",
                        (novo_id("resp"), campos["caso_id"], campos["solicitacao_id"], campos["execucao_id"],
                         campos["agente"], campos["modo"], _json(campos["saida"]), _json(campos["evidencias"]),
                         campos["exige_humano"], campos["status_tecnico"]))
            return cur.fetchone()

    def listar_respostas(self, caso_id):
        with db.registro() as cur:
            cur.execute("SELECT * FROM agentes.respostas WHERE caso_id = %s ORDER BY criada_em", (caso_id,))
            return cur.fetchall()

    # rodadas de reprodução histórica
    def criar_rodada(self, **campos):
        with db.registro() as cur:
            cur.execute("""INSERT INTO agentes.rodadas (id, inicio_simulado, relogio, limite, intervalo_s, status,
                                                        criada_por)
                           VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING *""",
                        (novo_id("rod"), campos["inicio_simulado"], campos["relogio"], campos["limite"],
                         campos["intervalo_s"], campos["status"], campos["criada_por"]))
            return cur.fetchone()

    def atualizar_rodada(self, rodada_id, **campos):
        permitidos = {"relogio", "cursor_ref", "processados", "status", "motivo_fim"}
        sets, valores = [], []
        for nome, valor in campos.items():
            if nome not in permitidos:
                raise ValueError(f"campo não atualizável: {nome}")
            sets.append(f"{nome} = %s")
            valores.append(valor)
        with db.registro() as cur:
            cur.execute(f"""UPDATE agentes.rodadas SET {', '.join(sets)}, atualizada_em = now()
                             WHERE id = %s RETURNING *""", (*valores, rodada_id))
            return cur.fetchone()

    def obter_rodada(self, rodada_id):
        with db.registro() as cur:
            cur.execute("SELECT * FROM agentes.rodadas WHERE id = %s", (rodada_id,))
            return cur.fetchone()

    def listar_rodadas(self, limite=20):
        with db.registro() as cur:
            cur.execute("SELECT * FROM agentes.rodadas ORDER BY criada_em DESC LIMIT %s", (limite,))
            return cur.fetchall()
