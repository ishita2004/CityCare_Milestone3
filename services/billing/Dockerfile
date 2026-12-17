# Build context is the repository root: docker build -f services/billing/Dockerfile .
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONPATH=/srv
RUN useradd --uid 10001 --no-create-home app
WORKDIR /srv
COPY common/requirements.txt common/requirements.txt
RUN pip install -r common/requirements.txt
COPY services/billing/requirements.txt extra.txt
RUN pip install -r extra.txt
COPY common common
COPY data/synthetic data/synthetic
COPY services/billing/migrations service/migrations
COPY services/billing/app service/app
WORKDIR /srv/service
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=4s --start-period=20s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health', timeout=3)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-server-header", "--timeout-keep-alive", "75"]
