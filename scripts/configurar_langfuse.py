"""Gera os segredos do Langfuse local e grava no .env (só os que ainda faltam).

Uso:  python scripts/configurar_langfuse.py
Depois:  docker compose --profile langfuse up -d   e   docker compose up -d --force-recreate api
Com o Langfuse no ar:  python scripts/configurar_langfuse.py --precos

Nada é sobrescrito: rodar de novo é seguro. Os valores nunca são impressos na tela.

--precos cadastra no Langfuse os preços dos modelos que os agentes usam (a tabela que vem com o
Langfuse não tem o gpt-4.1-mini). Os preços vêm de olist_agents/config.py, os mesmos do controle de
orçamento: assim o custo no Langfuse bate com o de agentes.execucoes. Token em cache é cobrado como
entrada normal, como no nosso orçamento (estimativa conservadora; a OpenAI cobra menos por ele).
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import secrets
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"


def _gerar() -> dict[str, str]:
    return {
        "LANGFUSE_PUBLIC_KEY": f"pk-lf-{secrets.token_hex(16)}",
        "LANGFUSE_SECRET_KEY": f"sk-lf-{secrets.token_hex(16)}",
        # API dos agentes rodando fora do Docker (testes, evals) usa este endereço;
        # dentro do Docker o compose troca por http://langfuse-web:3000.
        "LANGFUSE_BASE_URL": "http://localhost:3000",
        "LANGFUSE_INIT_USER_EMAIL": "admin@olist.local",
        "LANGFUSE_INIT_USER_PASSWORD": secrets.token_urlsafe(18),
        "LANGFUSE_NEXTAUTH_SECRET": secrets.token_hex(32),
        "LANGFUSE_SALT": secrets.token_hex(32),
        "LANGFUSE_ENCRYPTION_KEY": secrets.token_hex(32),  # 64 caracteres hex, exigido pelo Langfuse
        "LANGFUSE_PG_PASSWORD": secrets.token_hex(16),
        "LANGFUSE_CLICKHOUSE_PASSWORD": secrets.token_hex(16),
        "LANGFUSE_MINIO_PASSWORD": secrets.token_hex(16),
        "LANGFUSE_REDIS_PASSWORD": secrets.token_hex(16),
    }


def _chaves_existentes(texto: str) -> set[str]:
    chaves = set()
    for linha in texto.splitlines():
        linha = linha.strip()
        if linha and not linha.startswith("#") and "=" in linha:
            chave, valor = linha.split("=", 1)
            if valor.strip():
                chaves.add(chave.strip())
    return chaves


def _api(metodo: str, caminho: str, corpo: dict | None = None) -> dict:
    base = os.environ.get("LANGFUSE_BASE_URL", "http://localhost:3000").rstrip("/")
    chave = f"{os.environ['LANGFUSE_PUBLIC_KEY']}:{os.environ['LANGFUSE_SECRET_KEY']}"
    pedido = urllib.request.Request(
        base + caminho, method=metodo, data=json.dumps(corpo).encode() if corpo is not None else None,
        headers={"Authorization": "Basic " + base64.b64encode(chave.encode()).decode(),
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(pedido, timeout=20) as resposta:
        texto = resposta.read()
    return json.loads(texto) if texto else {}


def cadastrar_precos() -> None:
    """Cria (ou recria) no projeto do Langfuse um modelo por entrada de PRICES_PER_MTOKEN."""
    sys.path.insert(0, str(ROOT))
    from olist_agents.config import PRICES_PER_MTOKEN, settings  # carrega o .env

    from olist_agents.observabilidade import configuracao
    pode, motivo = configuracao()
    if not pode:
        raise SystemExit(f"Langfuse não configurado: {motivo}")
    existentes = _api("GET", "/api/public/models?limit=100").get("data", [])
    for nome in PRICES_PER_MTOKEN:
        for antigo in existentes:
            if antigo["modelName"] == nome and not antigo.get("isLangfuseManaged"):
                _api("DELETE", f"/api/public/models/{antigo['id']}")
        entrada, saida = (p / 1_000_000 for p in settings.price(nome))
        _api("POST", "/api/public/models", {
            "modelName": nome,
            # aceita o nome com data de versão que a OpenAI devolve (ex.: gpt-4.1-mini-2025-04-14)
            "matchPattern": rf"(?i)^({re.escape(nome)})(-\d{{4}}-\d{{2}}-\d{{2}})?$",
            "unit": "TOKENS",
            "pricingTiers": [{"name": "Standard", "isDefault": True, "priority": 0, "conditions": [],
                              "prices": {"input": entrada, "output": saida, "input_cached_tokens": entrada}}],
        })
        print(f"  {nome}: US$ {entrada * 1e6:.2f} / US$ {saida * 1e6:.2f} por 1M tokens (entrada / saída)")
    print("Preços cadastrados. Valem para os traces novos (os antigos ficam sem custo).")


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("--precos", action="store_true", help="cadastra os preços dos modelos no Langfuse")
    if args.parse_args().precos:
        cadastrar_precos()
        return
    if not ENV.exists():
        raise SystemExit("Não achei o .env. Rode antes: python scripts/primeira_instalacao.py")
    texto = ENV.read_text(encoding="utf-8")
    existentes = _chaves_existentes(texto)
    novos = {k: v for k, v in _gerar().items() if k not in existentes}
    if not novos:
        print("Langfuse já configurado no .env. Nada mudou.")
    else:
        bloco = "\n# Langfuse local (gerado por scripts/configurar_langfuse.py)\n"
        bloco += "".join(f"{k}={v}\n" for k, v in novos.items())
        ENV.write_text(texto.rstrip("\n") + "\n" + bloco, encoding="utf-8")
        print(f"Gravei {len(novos)} valores do Langfuse no .env.")
    print("\nPróximos passos:")
    print("  docker compose --profile langfuse up -d")
    print("  docker compose up -d --force-recreate api")
    print("  python scripts/configurar_langfuse.py --precos   (com o Langfuse no ar)")
    print("\nAcesso: http://localhost:3000")
    print("  usuário: valor de LANGFUSE_INIT_USER_EMAIL no .env")
    print("  senha:   valor de LANGFUSE_INIT_USER_PASSWORD no .env")


if __name__ == "__main__":
    main()
