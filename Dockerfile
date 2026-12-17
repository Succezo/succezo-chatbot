# Backend image. Frontend runs from the same repo (see docker-compose.yml).
FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends build-essential cmake \
    && rm -rf /var/lib/apt/lists/*
# pip-audit (v1.3) flags old pip's tar extraction; upgrade pip first.
RUN pip install --no-cache-dir --upgrade pip
COPY pyproject.toml ./
# Core deps first (fast layer), then full extras. v1.1 silently fell back
# to core-only if the full install failed, hiding a broken image — that
# fallback is removed: a failed full install must fail the build.
RUN pip install --no-cache-dir -e . && pip install --no-cache-dir -e .[full]
COPY . .
RUN mkdir -p models data_store \
    && groupadd -r appuser -g 1000 2>/dev/null || true \
    && useradd -r -u 1000 -g appuser appuser 2>/dev/null || true \
    && chown -R appuser:appuser /app
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health', timeout=4)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
