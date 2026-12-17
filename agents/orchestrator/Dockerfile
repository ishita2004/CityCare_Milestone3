# Build context is the repository root: docker build -f agents/orchestrator/Dockerfile .
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONPATH=/srv:/srv/agents
RUN useradd --uid 10001 --no-create-home app
WORKDIR /srv
COPY common/requirements.txt common/requirements.txt
RUN pip install -r common/requirements.txt
COPY agents/requirements.txt agents/requirements.txt
RUN pip install -r agents/requirements.txt
COPY common common
COPY data/knowledge data/knowledge
COPY agents/base agents/base
COPY agents/guardrails agents/guardrails
COPY agents/rag agents/rag
COPY agents/orchestrator/migrations service/migrations
COPY agents/orchestrator/app service/app
WORKDIR /srv/service
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=4s --start-period=30s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health', timeout=3)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-server-header", "--timeout-keep-alive", "75"]
