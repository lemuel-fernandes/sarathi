FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY core ./core
COPY pipelines ./pipelines
COPY evals ./evals
COPY clients ./clients
COPY packs ./packs
RUN pip install . \
    && useradd --create-home --uid 10001 app \
    && chown -R app:app /app

USER app

EXPOSE 8000

CMD ["uvicorn", "core.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
