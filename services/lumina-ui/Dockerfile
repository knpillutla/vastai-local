# Lumina Studio — Web UI & Control Plane Container (Standalone Repo-Ready Service)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LUMINA_HOST=0.0.0.0 \
    LUMINA_PORT=8765 \
    LUMINA_BASE_DIR=/data/vast-stories

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg \
        curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY studio/ /app/studio/
COPY prompts/ /app/prompts/
COPY scripts/ /app/scripts/
COPY api/ /app/api/

EXPOSE 8765

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8765/api/meta || exit 1

CMD ["python", "-m", "uvicorn", "studio.app:app", "--host", "0.0.0.0", "--port", "8765"]
