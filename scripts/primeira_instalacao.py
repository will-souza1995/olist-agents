"""Primeira instalação do banco numa máquina nova. Uso: python scripts/primeira_instalacao.py --confirm

Pré-requisitos: .env preenchido (copie de .env.example), o ZIP da Olist em pipeline/data/raw/archive.zip
e o Postgres no ar:  docker volume create postgres_data  e  docker compose up -d postgres

Faz, em ordem, e pula o que já estiver pronto (pode rodar de novo sem estragar nada):
1. roles de menor privilégio (olist_analytics_ro, olist_ops_owner/migrator/runtime) e o banco olist_ops;
2. estrutura RAW/STAGING/CURATED do olist_db (pipeline/database/sql 001–005; o 006 entra após a carga RAW);
3. carga do ZIP original em RAW (ingestão auditada da Fase 2);
4. pipeline acadêmico RAW → STAGING → CURATED;
5. views dos agentes, pgvector e registro de casos (scripts/setup_db.py);
6. índice do RAG só textual, sem custo (scripts/indexar_conhecimento.py --sem-embeddings).

Não apaga nada, não recarrega dados que já existem e não imprime senhas. Não chama a OpenAI.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
PIPELINE = ROOT / "pipeline"
ZIP = PIPELINE / "data" / "raw" / "archive.zip"
# A ingestão confere a estrutura exata (9 tabelas em STAGING) antes de carregar; o 006 cria as tabelas de
# auditoria da transformação e por isso entra só depois da carga RAW, antes do pipeline acadêmico.
DDL_ANTES_DA_CARGA = ["001_schemas.sql", "002_raw_tables.sql", "003_staging_tables.sql", "004_curated_tables.sql",
                      "005_indexes.sql"]
DDL_DEPOIS_DA_CARGA = "006_staging_transform_audit.sql"


def ler_env() -> dict[str, str]:
    arquivo = ROOT / ".env"
    if not arquivo.exists():
        raise SystemExit("Falta o .env na raiz do projeto. Copie .env.example para .env e preencha as senhas.")
    valores = {}
    for linha in arquivo.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if linha and not linha.startswith("#") and "=" in linha:
            chave, valor = linha.split("=", 1)
            valores[chave.strip()] = valor.strip().strip('"').strip("'")
    return {**valores, **{k: v for k, v in os.environ.items() if k in valores}}


def passo(n: int, texto: str) -> None:
    print(f"\n[{n}/6] {texto}", flush=True)


def conectar(env: dict[str, str], banco: str) -> psycopg.Connection:
    porta = int(env.get("DB_PORT") or env.get("POSTGRES_PORT") or "5432")
    for tentativa in range(30):
        try:
            return psycopg.connect(host="127.0.0.1", port=porta, dbname=banco, user=env["POSTGRES_USER"],
                                   password=env["POSTGRES_PASSWORD"], autocommit=True, connect_timeout=5)
        except psycopg.OperationalError:
            if tentativa == 0:
                print(f"  aguardando o Postgres na porta {porta}…", flush=True)
            time.sleep(2)
    raise SystemExit(f"Não consegui conectar ao Postgres em 127.0.0.1:{porta}. "
                     "Ele está no ar? (docker compose up -d postgres)")


def criar_role(cur, nome: str, senha: str | None) -> None:
    cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (nome,))
    if cur.fetchone():
        print(f"  role {nome}: já existe")
        return
    if senha is None:
        cur.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(nome)))
    else:
        cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(nome), sql.Literal(senha)))
    print(f"  role {nome}: criada")


def contar(cur, schema: str, tabela: str) -> int:
    cur.execute("SELECT to_regclass(%s)", (f"{schema}.{tabela}",))
    if cur.fetchone()[0] is None:
        return -1
    cur.execute(sql.SQL("SELECT count(*) FROM {}.{}").format(sql.Identifier(schema), sql.Identifier(tabela)))
    return cur.fetchone()[0]


def rodar(comando: list[str], pasta: Path, env: dict[str, str], pythonpath: Path | None = None) -> None:
    ambiente = {**os.environ, **env, "PYTHONIOENCODING": "utf-8", **({"PYTHONPATH": str(pythonpath)} if pythonpath else {}),
                "POSTGRES_HOST": "127.0.0.1", "POSTGRES_PORT": env.get("DB_PORT") or env.get("POSTGRES_PORT") or "5432"}
    resultado = subprocess.run([sys.executable, *comando], cwd=pasta, env=ambiente)
    if resultado.returncode != 0:
        raise SystemExit(f"Falhou: {' '.join(comando)} (veja a mensagem acima). Corrija e rode este script de novo.")


def main() -> int:
    sys.stdout.reconfigure(line_buffering=True)  # mensagens na ordem certa, intercaladas com os subprocessos
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--confirm", action="store_true", help="executa de fato a instalação")
    if not parser.parse_args().confirm:
        print("Nada foi feito. Leia o que o script faz (python scripts/primeira_instalacao.py -h) e use --confirm.")
        return 1
    env = ler_env()
    faltando = [k for k in ("POSTGRES_USER", "POSTGRES_PASSWORD", "OLIST_ANALYTICS_PASSWORD",
                            "olist_ops_runtime", "olist_ops_migrator") if not env.get(k)]
    if faltando:
        raise SystemExit("Preencha no .env: " + ", ".join(faltando))
    if env.get("POSTGRES_DB", "olist_db") != "olist_db":
        raise SystemExit("POSTGRES_DB precisa ser olist_db (é o nome que o pipeline e os agentes usam).")
    if not ZIP.exists():
        raise SystemExit(f"Falta o dataset: coloque o archive.zip da Olist (Kaggle) em {ZIP.relative_to(ROOT)}")

    passo(1, "Roles de menor privilégio e banco olist_ops")
    with conectar(env, "olist_db") as conn, conn.cursor() as cur:
        criar_role(cur, "olist_analytics_ro", env["OLIST_ANALYTICS_PASSWORD"])
        criar_role(cur, "olist_ops_owner", None)
        criar_role(cur, "olist_ops_migrator", env["olist_ops_migrator"])
        criar_role(cur, "olist_ops_runtime", env["olist_ops_runtime"])
        cur.execute("GRANT olist_ops_owner TO olist_ops_migrator")
        cur.execute("SELECT 1 FROM pg_database WHERE datname = 'olist_ops'")
        if cur.fetchone():
            print("  banco olist_ops: já existe")
        else:
            cur.execute("CREATE DATABASE olist_ops OWNER olist_ops_owner")
            print("  banco olist_ops: criado")

        passo(2, "Estrutura RAW / STAGING / CURATED do olist_db")
        if contar(cur, "curated", "orders") >= 0:
            print("  já existe")
        else:
            for arquivo in DDL_ANTES_DA_CARGA:
                cur.execute((PIPELINE / "database" / "sql" / arquivo).read_text(encoding="utf-8"))
                print(f"  aplicado {arquivo}")

        passo(3, "Carga do ZIP original em RAW (alguns minutos)")
        if contar(cur, "raw", "olist_orders_dataset") > 0:
            print("  RAW já carregada")
        else:
            # roda da raiz: a ingestão lê o .env da pasta atual, e o .env fica na raiz do projeto
            rodar(["-m", "src.ingestion", "--load", "--archive", str(ZIP)], ROOT, env, pythonpath=PIPELINE)

        passo(4, "Pipeline acadêmico RAW → STAGING → CURATED (alguns minutos)")
        if contar(cur, "staging", "transform_run") < 0:
            cur.execute((PIPELINE / "database" / "sql" / DDL_DEPOIS_DA_CARGA).read_text(encoding="utf-8"))
            print(f"  aplicado {DDL_DEPOIS_DA_CARGA}")
        if contar(cur, "curated", "orders") > 0:
            print("  CURATED já carregada")
        else:
            rodar(["scripts/run_academic_pipeline.py", "--confirm-first-load"], PIPELINE, env)

    passo(5, "Views dos agentes, pgvector e registro de casos")
    rodar(["scripts/setup_db.py", "--confirm"], ROOT, env)

    passo(6, "Índice do RAG (só texto, sem custo)")
    rodar(["scripts/indexar_conhecimento.py", "--confirm", "--sem-embeddings"], ROOT, env)

    print("\nPronto. Agora suba a API e a interface:  docker compose up -d --build api web")
    print("e abra http://127.0.0.1:" + (env.get("WEB_PORT") or "8080"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
