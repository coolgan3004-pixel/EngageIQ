# EngageIQ API (FastAPI). Build context: repository root.
# The app runs from source (it finds config/ and alembic/ next to app/), so only dependencies are installed.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv/engageiq

COPY requirements.txt ./
RUN pip install -r requirements.txt "psycopg[binary]>=3.1,<4" \
    && useradd --create-home --uid 10001 engageiq

COPY alembic.ini ./
COPY alembic ./alembic
COPY config ./config
COPY app ./app
RUN mkdir -p data/database data/logs data/uploads && chown -R engageiq /srv/engageiq/data
USER engageiq

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"
CMD ["uvicorn", "app.presentation.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
