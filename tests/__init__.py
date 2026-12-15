"""Testes do protótipo."""
import os

# Testes nunca mandam traces ao Langfuse, mesmo com as chaves no .env.
os.environ["FIAP_LANGFUSE"] = "0"
