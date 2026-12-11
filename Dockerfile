# syntax=docker/dockerfile:1
# Image de Paddock : interface construite par esbuild, puis serveur Python (uvicorn) qui sert l'API, le connecteur
# MCP et l'interface. Reprise de Maze (Dockerfile) : voir backend/paddock/core/PROVENANCE.md.
# Images de base épinglées par empreinte (mêmes valeurs que Maze au commit 15efcb8).

# --- Étape 1 : construction de l'interface -----------------------------------
FROM node:22-alpine@sha256:0a7108bf6c7bf5de370ffb1a3ed6be93d405b43ff159f681a8d18c0e2bc2e402 AS frontend
WORKDIR /build
COPY frontend/package*.json ./
# Verrou package-lock.json : npm ci quand il est dans le dépôt ; sinon npm install (versions directes épinglées
# dans package.json, versions transitives non figées).
RUN if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; \
    else echo "AVERTISSEMENT : frontend/package-lock.json absent, npm install" >&2; npm install --no-audit --no-fund; fi
COPY frontend/ ./
RUN npm run build

# --- Étape 2 : image d'exécution ---------------------------------------------
FROM python:3.13-slim@sha256:70729b46c69b4f1e97c4822c1af3df53a1476cf5ddc6c087c0c10bc3a5678c2f

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PADDOCK_DATA_DIR=/data \
    PADDOCK_STATIC_DIR=/app/static

WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/paddock ./paddock
COPY LICENSE ./LICENSE
COPY --from=frontend /build/dist ./static

RUN groupadd --system --gid 1000 paddock \
    && useradd --system --uid 1000 --gid 1000 --no-create-home --home-dir /app paddock \
    && mkdir -p /data \
    && chown paddock:paddock /data
USER paddock

VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"

ARG PADDOCK_VERSION=dev
ENV PADDOCK_VERSION=${PADDOCK_VERSION}

# Proxys de confiance (lus par uvicorn, réglables dans le compose) : par défaut les réseaux privés et locaux, jamais
# « * » (X-Forwarded-For serait alors choisi par le client et la limitation des tentatives contournée).
ENV FORWARDED_ALLOW_IPS=127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,::1,fc00::/7
CMD ["uvicorn", "paddock.app:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
