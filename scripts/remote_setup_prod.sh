#!/usr/bin/env bash
set -euo pipefail

echo "=== [PROD 1/3] Installing uv (fast Python env manager for LTX-2.5) ==="
if ! command -v uv >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
fi
export PATH="$HOME/.local/bin:$PATH"
uv --version

echo "=== [PROD 2/3] Cloning & syncing official Lightricks/LTX-2 repo ==="
mkdir -p /workspace/models/ltx-2.5 /workspace/outputs
if [ ! -d "/workspace/LTX-2/.git" ]; then
    git clone https://github.com/Lightricks/LTX-2.git /workspace/LTX-2
else
    git -C /workspace/LTX-2 pull --ff-only || true
fi

cd /workspace/LTX-2
uv sync

echo "=== [PROD 3/4] Downloading Lightricks/LTX-2.5 distilled weights + distilled LoRA ==="
export HF_HOME=/workspace/models
export HF_XET_HIGH_PERFORMANCE=1

# Ensure huggingface_hub CLI + hf_transfer are available
pip install --upgrade --no-cache-dir huggingface_hub hf_transfer >/dev/null

HF_CLI="hf"
if ! command -v hf >/dev/null 2>&1; then
    HF_CLI="huggingface-cli"
fi

if [ -z "${HF_TOKEN:-}" ]; then
    echo "WARNING: HF_TOKEN is not set. Lightricks/LTX-2.5 is a gated Hugging Face repo."
    echo "Set account.hf_token in config.toml (or export HF_TOKEN) and accept the license at:"
    echo "  https://huggingface.co/Lightricks/LTX-2.5"
fi

$HF_CLI download Lightricks/LTX-2.5 \
    diffusion_models/ltx-2.5-22b-distilled-transformer-bf16.safetensors \
    text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors \
    vae/ltx-2.5-video-vae-bf16.safetensors \
    vae/ltx-2.5-audio-vae-bf16.safetensors \
    model_patches/ltx-2.5-duration-head-bf16.safetensors \
    latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors \
    loras/ltx-2.5-22b-distilled-lora-450-bf16.safetensors \
    --local-dir /workspace/models/ltx-2.5

echo "=== [PROD 4/4] Downloading official LTX-2.5 Creative Lab LoRAs ==="
LORA_DIR="/workspace/models/ltx-2.5/loras"
mkdir -p "$LORA_DIR"

LORA_REPOS=(
    "Lightricks/LTX-2.5-22b-IC-LoRA-Refine-Details"
    "Lightricks/LTX-2.5-22b-IC-LoRA-Pixel-Spatial-Upscaler"
    "Lightricks/LTX-2.5-22b-IC-LoRA-Ingredients"
    "Lightricks/LTX-2.5-22b-LoRA-Slow-Motion-Control"
)

for repo in "${LORA_REPOS[@]}"; do
    echo "Downloading LoRA: $repo"
    if ! $HF_CLI download "$repo" --include "*.safetensors" --local-dir "$LORA_DIR"; then
        echo "  Skipped $repo (accept license on https://huggingface.co/$repo if gated)."
    fi
done

echo "=== [PROD 5/5] Downloading open-source image weights (FLUX.2-klein-4B + Z-Image-Turbo; optional Qwen-Image-Edit-2511) ==="
pip install -q --upgrade "brotli>=1.2.0" 2>/dev/null || true
mkdir -p /workspace/models/flux2-klein-4b /workspace/models/z-image-turbo /workspace/models/qwen-image-edit-2511
$HF_CLI download black-forest-labs/FLUX.2-klein-4B --local-dir /workspace/models/flux2-klein-4b \
    || echo "  Skipped FLUX.2-klein-4B (will download on first use if HF_TOKEN has access)."
$HF_CLI download Tongyi-MAI/Z-Image-Turbo --local-dir /workspace/models/z-image-turbo \
    || echo "  Skipped Z-Image-Turbo (will download on first use)."
if [ "${DOWNLOAD_QWEN_IMAGE:-0}" = "1" ]; then
    $HF_CLI download Qwen/Qwen-Image-Edit-2511 --local-dir /workspace/models/qwen-image-edit-2511 \
        || echo "  Skipped Qwen-Image-Edit-2511 (will download on first use)."
fi

echo "=== [PROD 6/6] Pulling local Ollama Multi-LLM Router models (Qwen3 + Gemma 4 + Sarvam) ==="
if command -v ollama >/dev/null 2>&1; then
    export OLLAMA_MODELS=/workspace/models/ollama
    mkdir -p "$OLLAMA_MODELS"
    if ! curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
        nohup env OLLAMA_MODELS="$OLLAMA_MODELS" ollama serve >/workspace/ollama.log 2>&1 </dev/null &
        sleep 4
    fi
    #ollama pull qwen3:30b || ollama pull qwen3:14b || true
    ollama pull gemma4:26b || ollama pull gemma4:12b || true
    #ollama pull sarvam-m || true
fi

echo "=== LTX-2.5 + Open-Source Image Edit + Ollama Multi-LLM prod setup complete! ==="
echo "Downloaded LoRAs in $LORA_DIR:"
ls -lh "$LORA_DIR"/*.safetensors 2>/dev/null || true
echo "Generate a test video with:"
echo "  bash /workspace/run_ltx25.sh"
