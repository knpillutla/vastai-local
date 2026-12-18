#!/usr/bin/env bash
set -euo pipefail

echo "=== [1/4] Checking GPU and environment ==="
nvidia-smi || { echo "ERROR: nvidia-smi failed. Check NVIDIA driver / GPU passthrough."; exit 1; }

IS_CONTAINER=0
if [ -f "/.dockerenv" ] || grep -qaE 'docker|containerd|kubepods' /proc/1/cgroup 2>/dev/null; then
    IS_CONTAINER=1
fi

echo "=== [2/4] Installing system dependencies ==="
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
    ffmpeg \
    git \
    git-lfs \
    curl \
    ca-certificates \
    gnupg \
    tmux \
    htop \
    libgl1 \
    libglib2.0-0
git lfs install --skip-repo || true

echo "=== [3/4] Configuring Docker ==="
if [ "$IS_CONTAINER" -eq 1 ]; then
    echo "Detected standard Vast.ai Docker container environment."
    echo "Vast.ai already runs this instance inside Docker on the host GPU."
    echo "Skipping Docker daemon install (nested dockerd is not supported in standard containers)."
    echo "Tip: Use the included Dockerfile to build/push a custom image for future Vast.ai instances."
else
    echo "Detected VM / bare-metal Ubuntu environment. Installing Docker + NVIDIA Container Toolkit..."
    if ! command -v docker >/dev/null 2>&1; then
        curl -fsSL https://get.docker.com | sh
    fi

    if ! dpkg -s nvidia-container-toolkit >/dev/null 2>&1; then
        curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
            | gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
        curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
            | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
            | tee /etc/apt/sources.list.d/nvidia-container-toolkit.list >/dev/null
        apt-get update -qq
        apt-get install -y -qq nvidia-container-toolkit
    fi

    nvidia-ctk runtime configure --runtime=docker
    if command -v systemctl >/dev/null 2>&1 && systemctl is-system-running >/dev/null 2>&1; then
        systemctl enable --now docker
        systemctl restart docker
    else
        service docker restart || true
    fi
    docker --version
    echo "Docker + NVIDIA Container Toolkit configured."
fi

echo "=== [4/4] Setting up Python video generation environment (16GB VRAM) ==="
mkdir -p /workspace/models /workspace/outputs
export HF_HOME=/workspace/models

# Ensure PyTorch with CUDA is available
if ! python3 -c "import torch; assert torch.cuda.is_available()" 2>/dev/null; then
    echo "Installing PyTorch with CUDA 12.8 support (required for RTX 50-series / Blackwell)..."
    pip install --upgrade --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cu128
fi

pip install --upgrade --no-cache-dir \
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

python3 - <<'PY'
import torch
print(f"PyTorch: {torch.__version__}")
print(f"CUDA available: {torch.cuda.is_available()}")
if torch.cuda.is_available():
    print(f"GPU: {torch.cuda.get_device_name(0)}")
    print(f"VRAM: {torch.cuda.get_device_properties(0).total_memory / (1024**3):.1f} GB")
PY

echo "=== Setup complete! ==="
echo "Run your lightweight 16GB video test with:"
echo "  HF_HOME=/workspace/models python3 /workspace/test_video_gen.py"
