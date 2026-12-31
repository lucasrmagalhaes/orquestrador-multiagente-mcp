FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN useradd --create-home --shell /usr/sbin/nologin app

# As dependências travadas ficam em uma camada própria, antes do código.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml README.md ./
COPY src ./src
COPY mcp_servers ./mcp_servers

RUN pip install --no-cache-dir --no-deps . \
    && chown -R app:app /app

USER app

ENV LLM_PROVIDER=mock \
    ORQUESTRADOR_MCP=stdio \
    ORQUESTRADOR_RAIZ=/app \
    PORT=8080

# Dentro do contêiner o serviço precisa ouvir na rede dele. Por isso ele só inicia com
# ORQUESTRADOR_TOKEN definida.
ENV ORQUESTRADOR_HOST=0.0.0.0

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('PORT', '8080')}/health\")"]

CMD ["python", "-m", "orquestrador", "servir"]
