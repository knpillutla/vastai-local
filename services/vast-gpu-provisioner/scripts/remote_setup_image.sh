#!/usr/bin/env bash
set -euo pipefail

echo "=== [IMAGE-3090 1/2] Installing huggingface_hub + fast transfer tools ==="
export HF_HOME=/workspace/models
export HF_XET_HIGH_PERFORMANCE=1

pip install --upgrade --no-cache-dir huggingface_hub hf_transfer "brotli>=1.2.0" >/dev/null

HF_CLI="hf"
if ! command -v hf >/dev/null 2>&1; then
    HF_CLI="huggingface-cli"
fi

echo "=== [IMAGE-3090 2/2] Downloading Image Models ONLY (Z-Image-Turbo + FLUX.2-klein-4B; skips LTX-2.5!) ==="
mkdir -p /workspace/models/flux2-klein-4b /workspace/models/z-image-turbo /workspace/models/qwen-image-edit-2511 /workspace/outputs/jobs /workspace/api

$HF_CLI download black-forest-labs/FLUX.2-klein-4B --local-dir /workspace/models/flux2-klein-4b \
    || echo "  Skipped FLUX.2-klein-4B (will download on first use if HF_TOKEN has access)."

$HF_CLI download Tongyi-MAI/Z-Image-Turbo --local-dir /workspace/models/z-image-turbo \
    || echo "  Skipped Z-Image-Turbo (will download on first use)."

if [ "${DOWNLOAD_QWEN_IMAGE:-0}" = "1" ]; then
    $HF_CLI download Qwen/Qwen-Image-Edit-2511 --local-dir /workspace/models/qwen-image-edit-2511 \
        || echo "  Skipped Qwen-Image-Edit-2511 (will download on first use)."
fi

echo "=== Dedicated RTX 3090 Image Box setup complete! ==="
