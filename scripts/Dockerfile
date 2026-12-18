# Reusable Vast.ai Docker image for RTX 50-series (Blackwell, CUDA 12.8+) video generation
# Build & push once, then set `instance.image = "youruser/vast-video-gen:cu128"` in config.toml
# for instant pre-configured Vast.ai deployments.

FROM pytorch/pytorch:2.7.0-cuda12.8-cudnn9-runtime

ENV DEBIAN_FRONTEND=noninteractive \
    HF_HOME=/workspace/models \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    git \
    git-lfs \
    curl \
    tmux \
    htop \
    libgl1 \
    libglib2.0-0 \
    && git lfs install --skip-repo \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --upgrade --no-cache-dir \
    diffusers \
    transformers \
    accelerate \
    safetensors \
    ftfy \
    sentencepiece \
    protobuf \
    huggingface_hub \
    hf_transfer \
    "imageio[ffmpeg]"

WORKDIR /workspace
RUN mkdir -p /workspace/models /workspace/outputs
COPY test_video_gen.py /workspace/test_video_gen.py
