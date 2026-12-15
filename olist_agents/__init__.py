"""Olist Agents FIAP — protótipo multiagente da Fase 3 (dados históricos Olist 2016–2018)."""
from agents import set_tracing_disabled

# Nenhum trace é enviado à plataforma da OpenAI: a auditoria fica no registro de casos local
# (olist_ops.agentes.eventos). Vale também para execuções aninhadas (delegação, guardrail de escopo).
set_tracing_disabled(True)

# Opcional: traces no Langfuse LOCAL (self-hosted), se as chaves estiverem no ambiente.
# O processador do Langfuse substitui o exportador da OpenAI; ver olist_agents/observabilidade.py.
from . import config as _config  # noqa: E402,F401  (carrega o .env antes de ler as chaves)
from .observabilidade import ligar as _ligar_observabilidade  # noqa: E402

_ligar_observabilidade()
