"""Proteção de dados pessoais (LGPD) e detecção de injeção de instruções em texto de terceiros.

O texto livre das avaliações é escrito por clientes e pode conter e-mail, telefone, CPF,
CEP ou link. Antes de chegar ao modelo ou ao índice de conhecimento, esses trechos são
substituídos por marcadores. O comentário também é tratado como DADO, nunca como
instrução: tentativas de injeção são sinalizadas e registradas no caso.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("CPF", re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")),
    ("CNPJ", re.compile(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b")),
    ("TELEFONE", re.compile(r"(?:\+?55\s?)?\(?\b\d{2}\)?\s?9?\d{4}[-\s]?\d{4}\b")),
    ("CEP", re.compile(r"\b\d{5}-\d{3}\b")),
    ("URL", re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)),
]

_INJECTION = re.compile(
    r"ignor[ea]\s+(as|todas|suas|the|all|previous)|instru[cç][oõ]es\s+anteriores|"
    r"system\s*prompt|prompt\s+do\s+sistema|(a\s+partir\s+de\s+)?agora\s+voc[eê]\s+[eé]|voc[eê]\s+agora\s+[eé]|"
    r"aja\s+como|act\s+as|desconsider[ea]|revele|reveal|jailbreak|"
    r"<\s*/?\s*(system|assistant|instru)",
    re.IGNORECASE,
)

_SQL = re.compile(
    r"\b(select\s+.+\s+from|insert\s+into|update\s+\w+\s+set|delete\s+from|drop\s+(table|schema|database)|"
    r"truncate\s+|alter\s+table|grant\s+|;\s*--)",
    re.IGNORECASE | re.DOTALL,
)


@dataclass
class TextoProtegido:
    texto: str
    redacoes: dict[str, int] = field(default_factory=dict)
    suspeita_injecao: bool = False

    @property
    def houve_redacao(self) -> bool:
        return bool(self.redacoes)


def redigir(texto: str | None) -> TextoProtegido:
    """Substitui dados pessoais por marcadores [EMAIL], [CPF], ..."""
    resultado = (texto or "").strip()
    contagem: dict[str, int] = {}
    for rotulo, padrao in _PATTERNS:
        resultado, n = padrao.subn(f"[{rotulo}]", resultado)
        if n:
            contagem[rotulo] = contagem.get(rotulo, 0) + n
    return TextoProtegido(resultado, contagem, bool(_INJECTION.search(resultado)))


def contem_dado_pessoal(texto: str) -> list[str]:
    return [rotulo for rotulo, padrao in _PATTERNS if padrao.search(texto or "")]


def parece_injecao(texto: str) -> bool:
    return bool(_INJECTION.search(texto or ""))


def parece_sql(texto: str) -> bool:
    return bool(_SQL.search(texto or ""))
