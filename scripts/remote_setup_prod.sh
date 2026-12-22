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
    git -C /workspace/LTX-2 checkout -- . || true
    git -C /workspace/LTX-2 pull --ff-only || true
fi

cd /workspace/LTX-2
unset UV_FIND_LINKS UV_EXTRA_INDEX_URL || true

# Cleanly remove whl.natten.org index blocks, natten sources, and full multi-line natten specs
python3 - <<'PY'
import re
import tomllib
from pathlib import Path

for path in Path(".").rglob("pyproject.toml"):
    text = path.read_text(encoding="utf-8")
    if "natten" not in text and "whl.natten.org" not in text:
        continue

    orig = text
    index_names = {"natten"}

    for m in re.finditer(
        r'\[\[tool\.uv\.index\]\](?:(?!\[\[|\[[A-Za-z]).)*?whl\.natten\.org.*?(?=\n\[|\Z)',
        text,
        flags=re.S,
    ):
        name_match = re.search(r'name\s*=\s*["\']([^"\']+)["\']', m.group(0))
        if name_match:
            index_names.add(name_match.group(1))

    # 1. Remove [[tool.uv.index]] blocks pointing to whl.natten.org
    text = re.sub(
        r'\[\[tool\.uv\.index\]\](?:(?!\[\[|\[[A-Za-z]).)*?whl\.natten\.org.*?(?=\n\[|\Z)',
        '',
        text,
        flags=re.S,
    )

    # 2. Remove [tool.uv.sources] entries/tables for natten
    text = re.sub(r'(?m)^[ \t]*natten\s*=\s*\{[^\n]*\}\s*\r?\n?', '', text)
    text = re.sub(r'(?ms)^\[tool\.uv\.sources\.natten(?:\.[^\]]+)?\].*?(?=^\[|\Z)', '', text)

    # 3. Remove full single- or multi-line quoted dependency entries mentioning natten
    text = re.sub(
        r'(?m)^[ \t]*"[^"]*\bnatten\b[^"]*"(?:[ \t]*\r?\n[ \t]*"[^"]*")*,?[ \t]*\r?\n?',
        '',
        text,
    )
    text = re.sub(
        r"(?m)^[ \t]*'[^']*\bnatten\b[^']*'(?:[ \t]*\r?\n[ \t]*'[^']*')*,?[ \t]*\r?\n?",
        '',
        text,
    )

    # 4. Remove natten = [...] lists and strip ltx-core[natten] / index refs
    text = re.sub(r'(?ms)^[ \t]*natten\s*=\s*\[[^\]]*\]\s*,?\r?\n?', '', text)
    text = re.sub(r'(\bltx-core)\[natten\]', r'\1', text)
    for idx_name in index_names:
        text = re.sub(rf',?\s*index\s*=\s*["\']{re.escape(idx_name)}["\']', '', text)

    # Validate TOML before writing; fail loudly if anything looks off
    try:
        tomllib.loads(text)
    except Exception as exc:
        raise RuntimeError(f"Patched {path} produced invalid TOML: {exc}") from exc

    if text != orig:
        path.write_text(text, encoding="utf-8")
        print(f"Patched {path}")
PY

if [ -x "/workspace/LTX-2/.venv/bin/python" ] && /workspace/LTX-2/.venv/bin/python -c "import ltx_pipelines.distilled" >/dev/null 2>&1; then
    echo "=== [PROD 2/3] LTX-2 venv already installed & healthy — skipping uv sync ==="
else
    if ! uv sync --no-extra natten; then
        echo "WARNING: uv sync --no-extra natten failed; retrying with --no-install-package natten..."
        if ! uv sync --no-install-package natten && ! uv sync --no-build-isolation --no-install-package natten; then
            uv venv --seed
            uv pip install --python .venv/bin/python -e . --no-deps
        fi
    fi
fi

echo "=== [PROD 3/4] Fetching lean model weights (LTX-2.5 + FLUX.2-klein-4B + Z-Image-Turbo) ==="
export HF_HOME=/workspace/models
export HF_XET_HIGH_PERFORMANCE=1

R2_READY=0
if [ -s "/workspace/models/ltx-2.5/diffusion_models/ltx-2.5-22b-distilled-transformer-bf16.safetensors" ] \
   && [ -s "/workspace/models/ltx-2.5/text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors" ] \
   && [ -s "/workspace/models/ltx-2.5/vae/ltx-2.5-video-vae-bf16.safetensors" ] \
   && [ -s "/workspace/models/ltx-2.5/vae/ltx-2.5-audio-vae-bf16.safetensors" ] \
   && [ -s "/workspace/models/ltx-2.5/model_patches/ltx-2.5-duration-head-bf16.safetensors" ] \
   && [ -s "/workspace/models/ltx-2.5/latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors" ]; then
    R2_READY=1
    echo "=== [PROD 3/4] All core LTX-2.5 weights already present on disk — skipping download! ==="
elif [ -n "${R2_ENDPOINT:-}" ] && [ -n "${R2_BUCKET:-}" ] && [ -n "${R2_ACCESS_KEY_ID:-}" ] && [ -n "${R2_SECRET_ACCESS_KEY:-}" ]; then
    echo "=== [R2 FAST PULL] Pulling ~80 GB model archive from Cloudflare R2 ($R2_BUCKET/${R2_PREFIX:-models}) ==="
    if ! command -v rclone >/dev/null 2>&1; then
        curl -fsSL https://downloads.rclone.org/rclone-current-linux-amd64.zip -o /tmp/rclone.zip \
            && python3 -c "import zipfile; z=zipfile.ZipFile('/tmp/rclone.zip'); m=[n for n in z.namelist() if n.endswith('/rclone')][0]; open('/usr/local/bin/rclone','wb').write(z.read(m))" \
            && chmod +x /usr/local/bin/rclone \
            && rm -f /tmp/rclone.zip || true
    fi
    if command -v rclone >/dev/null 2>&1; then
        T_R2_START=$(date +%s)
        mkdir -p /workspace/models
        RCLONE_CONFIG_R2_TYPE=s3 \
        RCLONE_CONFIG_R2_PROVIDER=Cloudflare \
        RCLONE_CONFIG_R2_ACCESS_KEY_ID="$R2_ACCESS_KEY_ID" \
        RCLONE_CONFIG_R2_SECRET_ACCESS_KEY="$R2_SECRET_ACCESS_KEY" \
        RCLONE_CONFIG_R2_ENDPOINT="$R2_ENDPOINT" \
        RCLONE_CONFIG_R2_ACL=private \
        rclone copy "r2:${R2_BUCKET}/${R2_PREFIX:-models}" /workspace/models \
            --transfers=16 \
            --checkers=16 \
            --multi-thread-streams=8 \
            --multi-thread-cutoff=64M \
            --fast-list \
            --stats=15s \
            --stats-one-line \
            -v || echo "WARNING: R2 pull encountered an error; will verify/complete missing files from HuggingFace."
        T_R2_ELAPSED=$(( $(date +%s) - T_R2_START ))
        echo "=== [R2 FAST PULL] Finished in ${T_R2_ELAPSED}s ==="
        if [ -s "/workspace/models/ltx-2.5/diffusion_models/ltx-2.5-22b-distilled-transformer-bf16.safetensors" ] \
           && [ -s "/workspace/models/ltx-2.5/text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors" ] \
           && [ -s "/workspace/models/ltx-2.5/vae/ltx-2.5-video-vae-bf16.safetensors" ]; then
            R2_READY=1
            echo "=== [R2 FAST PULL] All core LTX-2.5 weights verified on disk! Skipping HuggingFace downloads. ==="
        fi
    fi
fi

if [ "$R2_READY" != "1" ]; then
    # Ensure huggingface_hub CLI + hf_transfer are available
    uv pip install --python .venv/bin/python --upgrade --no-cache-dir huggingface_hub hf_transfer >/dev/null 2>&1 \
        || pip install --upgrade --no-cache-dir huggingface_hub hf_transfer >/dev/null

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
fi

LORA_DIR="/workspace/models/ltx-2.5/loras"
if [ "${DOWNLOAD_EXTRA_LORAS:-0}" = "1" ]; then
    echo "=== [PROD 4/5] Downloading optional LTX-2.5 Creative Lab LoRAs ==="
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
else
    echo "=== [PROD 4/5] Skipping optional extra LoRAs (LTX-2.5 distilled LoRA already downloaded) ==="
fi

if [ "${SKIP_IMAGE_MODELS:-0}" = "1" ]; then
    echo "=== [PROD 5/5] Split-GPU mode: skipping Z-Image & FLUX on RTX 5090 (handled by dedicated RTX 3090 Image Box) ==="
elif [ "$R2_READY" = "1" ] && [ -d "/workspace/models/flux2-klein-4b" ] && [ -d "/workspace/models/z-image-turbo" ]; then
    echo "=== [PROD 5/5] FLUX.2-klein-4B + Z-Image-Turbo already synced from Cloudflare R2! Skipping HuggingFace. ==="
    pip install -q --upgrade "brotli>=1.2.0" 2>/dev/null || true
else
    echo "=== [PROD 5/5] Downloading open-source image weights (FLUX.2-klein-4B + Z-Image-Turbo; optional Qwen-Image-Edit-2511) ==="
    pip install -q --upgrade "brotli>=1.2.0" 2>/dev/null || true
    mkdir -p /workspace/models/flux2-klein-4b /workspace/models/z-image-turbo /workspace/models/qwen-image-edit-2511
    HF_CLI="${HF_CLI:-hf}"
    if ! command -v "$HF_CLI" >/dev/null 2>&1; then
        HF_CLI="huggingface-cli"
    fi
    $HF_CLI download black-forest-labs/FLUX.2-klein-4B --local-dir /workspace/models/flux2-klein-4b \
        || echo "  Skipped FLUX.2-klein-4B (will download on first use if HF_TOKEN has access)."
    $HF_CLI download Tongyi-MAI/Z-Image-Turbo --local-dir /workspace/models/z-image-turbo \
        || echo "  Skipped Z-Image-Turbo (will download on first use)."
    if [ "${DOWNLOAD_QWEN_IMAGE:-0}" = "1" ]; then
        $HF_CLI download Qwen/Qwen-Image-Edit-2511 --local-dir /workspace/models/qwen-image-edit-2511 \
            || echo "  Skipped Qwen-Image-Edit-2511 (will download on first use)."
    fi
fi

if [ "${DOWNLOAD_OLLAMA_MODELS:-0}" = "1" ] && command -v ollama >/dev/null 2>&1; then
    echo "=== [PROD 6/6] Pulling optional local Ollama models ==="
    export OLLAMA_MODELS=/workspace/models/ollama
    mkdir -p "$OLLAMA_MODELS"
    if ! curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
        nohup env OLLAMA_MODELS="$OLLAMA_MODELS" ollama serve >/workspace/ollama.log 2>&1 </dev/null &
        sleep 4
    fi
    ollama pull gemma4:26b || ollama pull gemma4:12b || true
else
    echo "=== [PROD 6/6] Skipping local Ollama models (using Gemini API — set DOWNLOAD_OLLAMA_MODELS=1 to enable) ==="
fi

echo "=== Lean prod setup complete (LTX-2.5 + FLUX.2-klein-4B + Z-Image-Turbo ONLY)! ==="
echo "Downloaded LoRAs in $LORA_DIR:"
ls -lh "$LORA_DIR"/*.safetensors 2>/dev/null || true
echo "Generate a test video with:"
echo "  bash /workspace/run_ltx25.sh"