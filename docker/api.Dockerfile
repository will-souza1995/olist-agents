# API dos agentes (FastAPI + OpenAI Agents SDK). Contexto = raiz do projeto.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt .
# CA corporativo opcional como build secret: usado só nesta etapa, não fica em camada nenhuma.
RUN --mount=type=secret,id=extra_ca,required=false \
    bundle="$(python -c 'import pip._vendor.certifi as c; print(c.where())')"; \
    cat "$bundle" /run/secrets/extra_ca > /tmp/ca.pem 2>/dev/null || cp "$bundle" /tmp/ca.pem; \
    PIP_CERT=/tmp/ca.pem pip install -r requirements.txt && rm -f /tmp/ca.pem

COPY olist_agents ./olist_agents

RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
  CMD python -c "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/saude', timeout=4).status == 200 else 1)"

CMD ["python", "-m", "uvicorn", "olist_agents.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
