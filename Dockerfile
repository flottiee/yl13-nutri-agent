FROM node:24-alpine AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/index.html frontend/vite.config.js ./
COPY frontend/public public
COPY frontend/src src
RUN npm run build

FROM python:3.12-slim AS catalogue
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY catalogue/requirements.txt catalogue/requirements.txt
RUN python -m pip install --no-cache-dir -r catalogue/requirements.txt
COPY catalogue/*.py catalogue/
RUN install -d -m 0700 -o 10001 -g 10001 /var/lib/catalogue \
    && install -m 0600 -o 10001 -g 10001 /dev/null /var/lib/catalogue/.keep
USER 10001:10001
CMD ["python", "-m", "catalogue"]

FROM python:3.12-slim AS api

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY backend/requirements.txt backend/requirements.txt
RUN python -m pip install --no-cache-dir -r backend/requirements.txt

COPY backend/*.py backend/
COPY catalogue/__init__.py catalogue/models.py catalogue/
COPY --from=frontend /build/dist frontend/dist
COPY rag/agent.py rag/embeddings.py rag/search.py rag/tools.py rag/
COPY rag/data/docs rag/data/docs
COPY rag/data/chunks_meta.jsonl rag/data/
RUN install -d -m 0700 -o 10001 -g 10001 /var/lib/nutri /app/rag/data/cache \
    && install -m 0600 -o 10001 -g 10001 /dev/null /var/lib/nutri/.keep \
    && install -m 0600 -o 10001 -g 10001 /dev/null /app/rag/data/cache/.keep

USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
