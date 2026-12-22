#!/usr/bin/env bash
set -euo pipefail

export PATH="$HOME/.local/bin:$PATH"
# Reduce CUDA VRAM fragmentation so 12-15s 1080p renders fit cleanly on 32 GB RTX 5090
export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"
# Release any cached Z-Image/FLUX model held in VRAM by the local FastAPI server before launching LTX-2.5
curl -sf -X POST http://127.0.0.1:8080/vram/clear >/dev/null 2>&1 || true
MODEL_DIR="/workspace/models/ltx-2.5"
PROMPT="${1:-A cinematic aerial shot of turquoise ocean waves crashing gently against a rugged coastline at golden hour, smooth camera motion, sharp details.}"
DURATION_SEC="${2:-10}"
OUTPUT_PATH="${3:-/workspace/outputs/test_output.mp4}"
IMAGE_PATH="${4:-}"
IMAGE_STRENGTH="${5:-1.0}"
DISABLE_AUDIO="${6:-0}"
WIDTH="${7:-1920}"
HEIGHT="${8:-1088}"
END_IMAGE_PATH="${9:-}"
END_IMAGE_STRENGTH="${10:-0.9}"

# Clamp duration to 1..12 seconds max (24 fps, 8k+1 frame rule: 5s=121, 10s=241, 12s=289)
if [ "$DURATION_SEC" -gt 12 ]; then
    echo "Clamping duration from ${DURATION_SEC}s to max 12s."
    DURATION_SEC=12
elif [ "$DURATION_SEC" -lt 1 ]; then
    DURATION_SEC=1
fi
NUM_FRAMES=$(( ((DURATION_SEC * 24 + 4) / 8) * 8 + 1 ))
if [ "$NUM_FRAMES" -gt 289 ]; then
    NUM_FRAMES=289
fi

# Resolution (default 1920x1088 16:9 landscape; 1088x1920 for 9:16 vertical Shorts)
FPS=24

mkdir -p "$(dirname "$OUTPUT_PATH")"
cd /workspace/LTX-2

echo "Generating LTX-2.5 video (${WIDTH}x${HEIGHT} @ ${FPS}fps, ${DURATION_SEC}s / ${NUM_FRAMES} frames)..."
echo "  Prompt: $PROMPT"
echo "  Output: $OUTPUT_PATH"

START_WALL=$(date '+%Y-%m-%d %H:%M:%S')
START_EPOCH=$(date +%s)
echo "Generation start time: $START_WALL"

EXTRA_ARGS=()
if [ -n "$IMAGE_PATH" ] && [ -f "$IMAGE_PATH" ]; then
    echo "  Start reference image: $IMAGE_PATH (frame=0, strength=$IMAGE_STRENGTH)"
    EXTRA_ARGS+=(--image "$IMAGE_PATH" 0 "$IMAGE_STRENGTH")
fi
if [ -n "$END_IMAGE_PATH" ] && [ -f "$END_IMAGE_PATH" ]; then
    LAST_FRAME_IDX=$((NUM_FRAMES - 1))
    echo "  End reference image:   $END_IMAGE_PATH (frame=${LAST_FRAME_IDX}, strength=$END_IMAGE_STRENGTH)"
    EXTRA_ARGS+=(--image "$END_IMAGE_PATH" "$LAST_FRAME_IDX" "$END_IMAGE_STRENGTH")
fi

uv run python -m ltx_pipelines.distilled \
    --transformer-path "$MODEL_DIR/diffusion_models/ltx-2.5-22b-distilled-transformer-bf16.safetensors" \
    --text-encoder-path "$MODEL_DIR/text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors" \
    --video-vae-path "$MODEL_DIR/vae/ltx-2.5-video-vae-bf16.safetensors" \
    --audio-vae-path "$MODEL_DIR/vae/ltx-2.5-audio-vae-bf16.safetensors" \
    --duration-head-path "$MODEL_DIR/model_patches/ltx-2.5-duration-head-bf16.safetensors" \
    --spatial-upsampler-path "$MODEL_DIR/latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors" \
    --quantization fp8-cast \
    --width "$WIDTH" \
    --height "$HEIGHT" \
    --num-frames "$NUM_FRAMES" \
    --frame-rate "$FPS" \
    --prompt "$PROMPT" \
    --seed 42 \
    --output-path "$OUTPUT_PATH" \
    "${EXTRA_ARGS[@]}"

END_WALL=$(date '+%Y-%m-%d %H:%M:%S')
END_EPOCH=$(date +%s)
TOTAL_SEC=$((END_EPOCH - START_EPOCH))

if [ "$DISABLE_AUDIO" = "1" ] || [ "$DISABLE_AUDIO" = "true" ]; then
    echo "Stripping audio track (--no-audio enabled)..."
    ffmpeg -y -loglevel error -i "$OUTPUT_PATH" -c:v copy -an "${OUTPUT_PATH}.noaudio.mp4" \
        && mv "${OUTPUT_PATH}.noaudio.mp4" "$OUTPUT_PATH"
fi

echo "Saved LTX-2.5 video to: $OUTPUT_PATH"
echo "Start time: $START_WALL"
echo "End time:   $END_WALL"
echo "Total time to generate ${DURATION_SEC}s video: ${TOTAL_SEC}s"

cat > "${OUTPUT_PATH}.meta.json" <<EOF
{
  "model": "Lightricks/LTX-2.5 (distilled, fp8-cast)",
  "resolution": "${WIDTH}x${HEIGHT}",
  "fps": ${FPS},
  "frames": ${NUM_FRAMES},
  "duration_sec": ${DURATION_SEC},
  "start_time": "${START_WALL}",
  "end_time": "${END_WALL}",
  "generation_time_sec": ${TOTAL_SEC},
  "total_time_sec": ${TOTAL_SEC}
}
EOF
