"""Configuração central lida do ambiente (.env na raiz do projeto).

Nenhum valor secreto é registrado em log: o módulo só expõe se uma chave existe.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Preços estimados por 1 milhão de tokens (USD). Servem só para o controle de
# orçamento local; confira a tabela oficial da OpenAI e ajuste por variável de
# ambiente (OPENAI_PRICE_IN / OPENAI_PRICE_OUT) se o seu modelo for outro.
PRICES_PER_MTOKEN: dict[str, tuple[float, float]] = {
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4o-mini": (0.15, 0.60),
    "text-embedding-3-small": (0.02, 0.0),
}


def _load_dotenv() -> None:
    """Carrega .env sem sobrescrever variáveis já definidas (Docker tem precedência)."""
    path = ROOT / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def _configurar_ca_corporativo() -> None:
    """Redes com inspeção TLS (proxy corporativo) exigem confiar no CA da empresa.

    Se EXTRA_CA_CERT_FILE aponta para um certificado não vazio, gera um pacote = CAs públicos
    (certifi) + CA corporativo e o expõe em SSL_CERT_FILE, que o httpx (cliente da OpenAI) respeita.
    O certificado nunca é copiado para a imagem Docker: no container ele é montado só para leitura.
    """
    if os.environ.get("SSL_CERT_FILE"):
        return
    caminho = os.environ.get("EXTRA_CA_CERT_FILE", "").strip()
    if not caminho:
        return
    arquivo = Path(caminho)
    if not arquivo.is_absolute():
        arquivo = ROOT / arquivo
    if not arquivo.is_file() or arquivo.stat().st_size == 0:
        return
    import certifi
    import tempfile

    pacote = Path(tempfile.gettempdir()) / "olist-agents-ca-bundle.pem"
    pacote.write_text(Path(certifi.where()).read_text(encoding="utf-8") + "\n"
                      + arquivo.read_text(encoding="utf-8"), encoding="utf-8")
    os.environ["SSL_CERT_FILE"] = str(pacote)


_configurar_ca_corporativo()


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    db_host: str = _env("DB_HOST", "127.0.0.1")
    db_port: int = int(_env("DB_PORT", "5432"))
    # Leitura dos dados históricos: role somente leitura, nunca a administrativa.
    analytics_db: str = _env("POSTGRES_DB", "olist_db")
    analytics_user: str = _env("ANALYTICS_DB_USER", "olist_analytics_ro")
    analytics_password: str = _env("OLIST_ANALYTICS_PASSWORD")
    # Registro de casos (memória operacional): role de runtime sem DDL.
    ops_db: str = _env("OPS_DB_NAME", "olist_ops")
    ops_user: str = _env("OPS_DB_USER", "olist_ops_runtime")
    ops_password: str = _env("olist_ops_runtime")

    openai_model: str = _env("OPENAI_MODEL", "gpt-4.1-mini")
    guardrail_model: str = _env("OPENAI_GUARDRAIL_MODEL", "gpt-4o-mini")
    embedding_model: str = _env("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
    budget_usd: float = float(_env("FIAP_BUDGET_USD", "3.00"))
    max_turns: int = int(_env("FIAP_MAX_TURNS", "10"))
    run_timeout_s: int = int(_env("FIAP_RUN_TIMEOUT_S", "150"))
    max_tool_calls: int = int(_env("FIAP_MAX_TOOL_CALLS", "20"))
    # fila de casos: quantos casos os agentes tratam ao mesmo tempo e quanto do orçamento cada um reserva
    trabalhadores: int = int(_env("FIAP_TRABALHADORES", "4"))
    reserva_por_caso_usd: float = float(_env("FIAP_RESERVA_POR_CASO_USD", "0.03"))
    openai_max_retries: int = int(_env("FIAP_OPENAI_MAX_RETRIES", "6"))

    @property
    def has_openai_key(self) -> bool:
        return bool(_env("OPENAI_API_KEY"))

    def price(self, model: str) -> tuple[float, float]:
        override_in, override_out = _env("OPENAI_PRICE_IN"), _env("OPENAI_PRICE_OUT")
        if override_in and override_out and model == self.openai_model:
            return float(override_in), float(override_out)
        for name, price in PRICES_PER_MTOKEN.items():
            if model.startswith(name):
                return price
        return PRICES_PER_MTOKEN["gpt-4.1-mini"]


settings = Settings()


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = settings.price(model)
    return round((input_tokens * price_in + output_tokens * price_out) / 1_000_000, 6)
