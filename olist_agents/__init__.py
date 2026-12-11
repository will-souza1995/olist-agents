"""Olist Agents FIAP — protótipo multiagente da Fase 3 (dados históricos Olist 2016–2018)."""
from agents import set_tracing_disabled

# Nenhum trace é enviado à plataforma da OpenAI: a auditoria fica no registro de casos local
# (olist_ops.agentes.eventos). Vale também para execuções aninhadas (delegação, guardrail de escopo).
set_tracing_disabled(True)
