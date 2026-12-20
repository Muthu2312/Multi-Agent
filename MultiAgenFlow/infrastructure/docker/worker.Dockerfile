FROM python:3.12-slim

ARG INSTALL_DOCLING=false
ARG DOCLING_TORCH_INDEX=https://download.pytorch.org/whl/cpu

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/var/cache/docling \
    HUGGINGFACE_HUB_CACHE=/var/cache/docling \
    DOCLING_MODEL_CACHE_DIR=/var/cache/docling

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    libpq-dev \
    libgl1 \
    libglib2.0-0 \
    tesseract-ocr \
    poppler-utils \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt backend/requirements-docling.txt /app/
RUN pip install --default-timeout=180 --retries=5 --upgrade pip \
    && pip install --default-timeout=180 --retries=5 -r /app/requirements.txt \
    && if [ "$INSTALL_DOCLING" = "true" ]; then \
         pip install --default-timeout=300 --retries=5 --extra-index-url "$DOCLING_TORCH_INDEX" -r /app/requirements-docling.txt; \
       fi

COPY backend/ /app/

RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser \
    && mkdir -p /var/cache/docling \
    && chown -R appuser:appgroup /app /var/cache/docling
USER appuser

CMD ["celery", "-A", "app.workers.celery_app:celery_app", "worker", "--loglevel=info", "-Q", "ingestion,parsing,embedding,execution"]
