FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv/engageiq

COPY pyproject.toml ./
COPY app ./app
RUN pip install ".[postgres]" && useradd --create-home engageiq

COPY alembic.ini ./
COPY alembic ./alembic
COPY config ./config
RUN mkdir -p data/database data/logs && chown -R engageiq /srv/engageiq
USER engageiq

EXPOSE 8000
CMD ["uvicorn", "app.presentation.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
