# Build context is the repository root: docker build -f services/gateway/Dockerfile .
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONPATH=/srv
RUN useradd --uid 10001 --no-create-home app
WORKDIR /srv
COPY common/requirements.txt common/requirements.txt
RUN pip install -r common/requirements.txt
COPY common common
COPY data/synthetic data/synthetic
COPY monitoring/dashboards.json monitoring/dashboards.json
COPY events/topology.json events/topology.json
ENV DASHBOARD_FILE=/srv/monitoring/dashboards.json TOPOLOGY_FILE=/srv/events/topology.json
COPY data/knowledge/claim-rules.md data/knowledge/insurance-policy.md data/knowledge/
COPY agents/mcp_servers agents/mcp_servers
COPY services/gateway/app service/app
WORKDIR /srv/service
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=4s --start-period=20s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health', timeout=3)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-server-header", "--timeout-keep-alive", "75"]
