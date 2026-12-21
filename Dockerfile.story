# Lumina Studio — Story, Documentary, TTS, GPS Maps & FFmpeg Worker Container (Independent Service)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STORY_WORKER_PORT=8766 \
    LUMINA_BASE_DIR=/data/vast-stories

WORKDIR /app

# Install FFmpeg + Noto Unicode/Indic fonts (Telugu, Hindi, Tamil, Kannada, Malayalam, Arabic, Latin)
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg \
        curl \
        fontconfig \
        fonts-noto-core \
        fonts-noto-ui-core \
        fonts-noto-extra \
    && fc-cache -fv \
    && rm -rf /var/lib/apt/lists/*

COPY studio/requirements.story.txt /app/studio/requirements.story.txt
RUN pip install --no-cache-dir -r /app/studio/requirements.story.txt

COPY scripts/ /app/scripts/
COPY prompts/ /app/prompts/
COPY api/test_api_client.py /app/api/test_api_client.py
COPY studio/story_worker.py /app/studio/story_worker.py

EXPOSE 8766

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8766/health || exit 1

CMD ["python", "-m", "uvicorn", "studio.story_worker:app", "--host", "0.0.0.0", "--port", "8766"]
