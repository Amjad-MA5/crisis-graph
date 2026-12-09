# Crisis Graph — app image (web app + API + live watcher). Neo4j runs as its own container (docker-compose.yml).
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 CRISISGRAPH_HOST=0.0.0.0
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY crisisgraph/ ./crisisgraph/
COPY --from=web /web/dist ./frontend/dist
# data/ (scenarios + grid), live/ (incident inboxes) and data/processed/ are mounted as volumes
RUN useradd -m app && mkdir -p /app/data /app/live && chown -R app /app
USER app
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"
CMD ["python", "-m", "crisisgraph.api"]
