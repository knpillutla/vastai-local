#!/usr/bin/env python3
"""Open-source local GPU image generation & multi-reference editing runner for Vast.ai.

Supports:
  - flux:     black-forest-labs/FLUX.2-klein-4B (Apache 2.0, fast, native text-to-image + multi-image editing)
  - qwen:     Qwen/Qwen-Image-Edit-2511 (Apache 2.0, strong multi-person/multi-reference instruction editing)
  - omnigen2: OmniGen2/OmniGen2 (Apache 2.0, unified text-to-image + multi-reference editing)
  - zimage:   Tongyi-MAI/Z-Image-Turbo (Apache 2.0, ultra-fast 8-step 6B photorealistic T2I & img2img)

Runs in a child subprocess so 100% of GPU VRAM is freed immediately upon exit.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

os.environ.setdefault("HF_HOME", "/workspace/models")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

import torch  # noqa: E402
from PIL import Image  # noqa: E402


DEFAULT_IMAGE_NEGATIVE_PROMPT = (
    "extra arms, extra hands, third arm, duplicate limbs, extra fingers, fused fingers, mutated hands, "
    "missing forearm, floating objects, floating cups, duplicate watches, duplicate props, swapped heads, "
    "deformed face, cross-eyed, rolled-back eyes, oversized head, bobblehead, distorted body proportions, "
    "outfit color bleeding, plastic skin, airbrushed 3D CGI, blurry, low quality, text, labels, watermark"
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate or edit an image on local GPU using FLUX.2-klein or Qwen-Image-Edit.")
    parser.add_argument(
        "--model",
        choices=["flux", "qwen", "omnigen2", "zimage"],
        default="flux",
        help="Open-source image model (default: flux).",
    )
    parser.add_argument("--prompt", required=True, help="Generation or editing instruction prompt.")
    parser.add_argument("--negative-prompt", default=DEFAULT_IMAGE_NEGATIVE_PROMPT, help="Optional negative prompt.")
    parser.add_argument("--image", action="append", default=[], help="Optional reference image path(s) (repeatable for multi-ref editing).")
    parser.add_argument("--width", type=int, default=1536, help="Output width (default: 1536).")
    parser.add_argument("--height", type=int, default=1024, help="Output height (default: 1024).")
    parser.add_argument("--steps", type=int, default=0, help="Inference steps (0 = model default).")
    parser.add_argument("--seed", type=int, default=42, help="Random seed.")
    parser.add_argument("--output", required=True, help="Output PNG file path.")
    return parser.parse_args()


def _resolve_model_source(local_dir: str, repo_id: str) -> str:
    p = Path(local_dir)
    if (p / "model_index.json").exists() and (p / "vae").exists() and (p / "transformer").exists():
        return str(p)
    return repo_id


def run_flux(args: argparse.Namespace, ref_images: list[Image.Image]) -> Image.Image:
    from diffusers import Flux2KleinPipeline

    source = _resolve_model_source("/workspace/models/flux2-klein-4b", "black-forest-labs/FLUX.2-klein-4B")
    pipe = Flux2KleinPipeline.from_pretrained(source, torch_dtype=torch.bfloat16)
    pipe.to("cuda")

    gen = torch.Generator(device="cuda").manual_seed(args.seed)
    # FLUX.2-klein-4B is step-distilled: official BFL settings are 4 steps, guidance_scale=1.0
    steps = args.steps if args.steps > 0 else 4
    kwargs: dict = {
        "prompt": args.prompt,
        "width": args.width,
        "height": args.height,
        "num_inference_steps": steps,
        "guidance_scale": 1.0,
        "generator": gen,
    }
    if len(ref_images) == 1:
        kwargs["image"] = ref_images[0]
    elif len(ref_images) > 1:
        kwargs["image"] = ref_images

    with torch.inference_mode():
        return pipe(**kwargs).images[0]


def run_qwen(args: argparse.Namespace, ref_images: list[Image.Image]) -> Image.Image:
    from diffusers import PipelineQuantizationConfig, QwenImageEditPlusPipeline

    source = _resolve_model_source("/workspace/models/qwen-image-edit-2511", "Qwen/Qwen-Image-Edit-2511")
    try:
        # 4-bit NF4 shrinks the 20B transformer from ~40 GB -> ~11 GB so it stays 100% in 32 GB VRAM (~10x faster!)
        quant_cfg = PipelineQuantizationConfig(
            quant_backend="bitsandbytes_4bit",
            quant_kwargs={
                "load_in_4bit": True,
                "bnb_4bit_quant_type": "nf4",
                "bnb_4bit_compute_dtype": torch.bfloat16,
            },
            components_to_quantize=["transformer"],
        )
        pipe = QwenImageEditPlusPipeline.from_pretrained(
            source, torch_dtype=torch.bfloat16, quantization_config=quant_cfg
        )
        pipe.enable_model_cpu_offload()
    except Exception:
        # Fallback to BF16 sequential CPU offload if bitsandbytes isn't available
        pipe = QwenImageEditPlusPipeline.from_pretrained(source, torch_dtype=torch.bfloat16)
        pipe.enable_sequential_cpu_offload()

    if not ref_images:
        # Neutral studio canvas when generating a character sheet from scratch
        ref_images = [Image.new("RGB", (args.width, args.height), (225, 225, 225))]

    gen = torch.manual_seed(args.seed)
    steps = args.steps if args.steps > 0 else 20
    neg_prompt = (args.negative_prompt or "").strip() or DEFAULT_IMAGE_NEGATIVE_PROMPT
    inputs = {
        "image": ref_images,
        "prompt": args.prompt,
        "negative_prompt": neg_prompt,
        "width": args.width,
        "height": args.height,
        "true_cfg_scale": 4.0,
        "guidance_scale": 1.0,
        "num_inference_steps": steps,
        "num_images_per_prompt": 1,
        "generator": gen,
    }
    with torch.inference_mode():
        return pipe(**inputs).images[0]


def run_omnigen2(args: argparse.Namespace, ref_images: list[Image.Image]) -> Image.Image:
    from diffusers import DiffusionPipeline

    source = _resolve_model_source("/workspace/models/omnigen2", "OmniGen2/OmniGen2")
    pipe = DiffusionPipeline.from_pretrained(source, torch_dtype=torch.bfloat16, trust_remote_code=True)
    pipe.enable_model_cpu_offload()

    gen = torch.Generator(device="cuda").manual_seed(args.seed)
    steps = args.steps if args.steps > 0 else 30
    kwargs: dict = {
        "prompt": args.prompt,
        "width": args.width,
        "height": args.height,
        "num_inference_steps": steps,
        "generator": gen,
    }
    if ref_images:
        kwargs["input_images"] = ref_images

    with torch.inference_mode():
        try:
            return pipe(**kwargs).images[0]
        except TypeError:
            # Fallback if pipeline expects `image` instead of `input_images`
            kwargs.pop("input_images", None)
            if ref_images:
                kwargs["image"] = ref_images if len(ref_images) > 1 else ref_images[0]
            return pipe(**kwargs).images[0]


def run_zimage(args: argparse.Namespace, ref_images: list[Image.Image]) -> Image.Image:
    from diffusers import ZImageImg2ImgPipeline, ZImagePipeline

    source = _resolve_model_source("/workspace/models/z-image-turbo", "Tongyi-MAI/Z-Image-Turbo")
    gen = torch.Generator(device="cuda").manual_seed(args.seed)
    steps = args.steps if args.steps > 0 else 8

    if ref_images:
        pipe = ZImageImg2ImgPipeline.from_pretrained(source, torch_dtype=torch.bfloat16)
        pipe.to("cuda")
        init_img = ref_images[-1].resize((args.width, args.height))
        with torch.inference_mode():
            return pipe(
                prompt=args.prompt,
                image=init_img,
                strength=0.65,
                num_inference_steps=steps,
                guidance_scale=0.0,
                generator=gen,
            ).images[0]

    pipe = ZImagePipeline.from_pretrained(source, torch_dtype=torch.bfloat16)
    pipe.to("cuda")
    with torch.inference_mode():
        return pipe(
            prompt=args.prompt,
            width=args.width,
            height=args.height,
            num_inference_steps=steps,
            guidance_scale=0.0,
            generator=gen,
        ).images[0]


def main() -> int:
    args = parse_args()
    ref_images = [Image.open(p).convert("RGB") for p in args.image if Path(p).exists()]

    if args.model == "flux":
        out_img = run_flux(args, ref_images)
    elif args.model == "qwen":
        out_img = run_qwen(args, ref_images)
    elif args.model == "omnigen2":
        out_img = run_omnigen2(args, ref_images)
    else:
        out_img = run_zimage(args, ref_images)

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_img.save(out_path)
    print(f"Saved {args.model} image ({out_img.width}x{out_img.height}) -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
