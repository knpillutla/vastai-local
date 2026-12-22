#!/usr/bin/env python3
"""Render a high-CTR YouTube / Shorts / Reels thumbnail with a native-script curiosity hook banner.

Runs 100% locally on CPU in <1s (never touches GPU / never unloads video models):
- Windows: DirectWrite WPF (`Nirmala UI`) for native Indic/global shaping.
- Linux / Docker / macOS: Pillow + installed Noto Sans Bold/ExtraBold fonts (`/usr/share/fonts/truetype/noto/`).
"""

from __future__ import annotations

import argparse
import base64
import os
import shutil
import subprocess
import sys
from pathlib import Path


def _pick_noto_font(text: str) -> str | None:
    """Detect the dominant non-Latin script in `text` and return the best installed bold Noto font path."""
    script_ranges = [
        ("Telugu", 0x0C00, 0x0C7F),
        ("Devanagari", 0x0900, 0x097F),
        ("Tamil", 0x0B80, 0x0BFF),
        ("Kannada", 0x0C80, 0x0CFF),
        ("Malayalam", 0x0D00, 0x0D7F),
        ("Bengali", 0x0980, 0x09FF),
        ("Gujarati", 0x0A80, 0x0AFF),
        ("Gurmukhi", 0x0A00, 0x0A7F),
        ("Arabic", 0x0600, 0x06FF),
        ("Thai", 0x0E00, 0x0E7F),
    ]
    detected = ""
    for name, lo, hi in script_ranges:
        if any(lo <= ord(ch) <= hi for ch in text):
            detected = name
            break

    noto_dirs = [
        Path("/usr/share/fonts/truetype/noto"),
        Path("/usr/share/fonts/opentype/noto"),
        Path("/usr/share/fonts/truetype/dejavu"),
        Path("C:/Windows/Fonts"),
    ]

    candidates: list[str] = []
    if detected:
        candidates.extend([
            f"NotoSans{detected}-ExtraBold.ttf",
            f"NotoSans{detected}-Bold.ttf",
            f"NotoSans{detected}-SemiBold.ttf",
            f"NotoSans{detected}UI-Bold.ttf",
            f"NotoSans{detected}-Regular.ttf",
            f"NotoSans{detected}UI-Regular.ttf",
            f"NotoSerif{detected}-Bold.ttf",
        ])
    candidates.extend([
        "NotoSans-ExtraBold.ttf",
        "NotoSans-Bold.ttf",
        "NotoSansUI-Bold.ttf",
        "DejaVuSans-Bold.ttf",
        "NirmalaB.ttf",
        "arialbd.ttf",
    ])

    for d in noto_dirs:
        if not d.exists():
            continue
        for fname in candidates:
            p = d / fname
            if p.exists():
                return str(p)
        # Glob fallback for semi-condensed/variant Noto fonts (e.g. NotoSansTelugu-SemiCondensedBold.ttf)
        if detected:
            for pattern in (f"NotoSans{detected}*Bold*.ttf", f"NotoSans{detected}*.ttf"):
                matches = sorted(d.glob(pattern))
                if matches:
                    return str(matches[0])
    return None


def _wrap_text_pil(draw, text: str, font, max_width: float) -> list[str]:
    words = text.split()
    if not words:
        return [text]
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        test = f"{cur} {w}"
        bbox = draw.textbbox((0, 0), test, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            cur = test
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _render_thumbnail_pillow(
    image_path: Path,
    hook_text: str,
    output_path: Path,
    *,
    position: str = "bottom",
) -> Path | None:
    """Cross-platform CPU Pillow renderer (works inside Linux Docker containers without PowerShell)."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception as exc:
        print(f"Warning: Pillow unavailable for thumbnail render ({exc})", file=sys.stderr)
        return None

    base = Image.open(image_path).convert("RGBA")
    w, h = base.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    font_path = _pick_noto_font(hook_text)
    max_text_w = w * 0.82
    font_size = max(34, int(round(w * 0.056)))

    def _load_font(sz: int):
        if font_path:
            try:
                return ImageFont.truetype(font_path, sz)
            except Exception:
                pass
        return ImageFont.load_default()

    font = _load_font(font_size)
    lines = _wrap_text_pil(draw, hook_text.strip(), font, max_text_w)
    for _ in range(5):
        if len(lines) <= 2:
            break
        font_size = max(24, int(round(font_size * 0.88)))
        font = _load_font(font_size)
        lines = _wrap_text_pil(draw, hook_text.strip(), font, max_text_w)

    line_h = int(round(font_size * 1.32))
    stroke_w = max(2, int(round(font_size * 0.06)))
    line_widths = []
    for ln in lines:
        bb = draw.textbbox((0, 0), ln, font=font, stroke_width=stroke_w)
        line_widths.append(bb[2] - bb[0])
    text_block_w = max(line_widths) if line_widths else int(max_text_w)
    text_block_h = line_h * len(lines)

    pad_x = int(round(w * 0.055))
    pad_y = int(round(font_size * 0.42))
    box_w = min(int(round(w * 0.90)), text_block_w + pad_x * 2)
    box_h = text_block_h + pad_y * 2
    box_x = int(round((w - box_w) / 2.0))

    pos_val = "bottom" if position.lower().strip() == "bottom" else "top"
    if pos_val == "top":
        box_y = int(round(h * 0.03))
    else:
        box_y = int(round(h * 0.73 - (box_h / 2.0)))

    radius = min(28, max(12, int(round(box_h * 0.28))))
    border_w = max(3, int(round(w * 0.0045)))

    # 1. Soft drop shadow
    draw.rounded_rectangle(
        [box_x, box_y + 8, box_x + box_w, box_y + box_h + 8],
        radius=radius,
        fill=(0, 0, 0, 140),
    )
    # 2. Dark translucent pill + vibrant gold/amber border
    draw.rounded_rectangle(
        [box_x, box_y, box_x + box_w, box_y + box_h],
        radius=radius,
        fill=(16, 16, 22, 215),
        outline=(255, 204, 0, 255),
        width=border_w,
    )
    # 3. Centered bold warm-white text with crisp dark stroke
    cur_y = box_y + pad_y
    for ln, lw in zip(lines, line_widths):
        tx = int(round((w - lw) / 2.0))
        draw.text(
            (tx, cur_y),
            ln,
            font=font,
            fill=(255, 250, 235, 255),
            stroke_width=stroke_w,
            stroke_fill=(0, 0, 0, 255),
        )
        cur_y += line_h

    composed = Image.alpha_composite(base, overlay).convert("RGB")
    composed.save(output_path, format="PNG")
    return output_path if output_path.exists() and output_path.stat().st_size > 0 else None


def render_thumbnail(
    image_path: Path,
    hook_text: str,
    output_path: Path,
    *,
    position: str = "bottom",
) -> Path | None:
    """Burn a bold curiosity-question banner onto `image_path` -> `output_path` (100% CPU, <1s)."""
    if not image_path.exists() or not hook_text.strip():
        return None
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Linux / Docker / macOS -> Pillow + Noto fonts (fast, zero GPU, full Indic support)
    if os.name != "nt" or not shutil.which("powershell"):
        return _render_thumbnail_pillow(image_path, hook_text, output_path, position=position)

    # Windows -> native DirectWrite WPF shaping (with Pillow fallback on error)
    img_b64 = base64.b64encode(str(image_path.resolve()).encode("utf-8")).decode("ascii")
    out_b64 = base64.b64encode(str(output_path.resolve()).encode("utf-8")).decode("ascii")
    txt_b64 = base64.b64encode(hook_text.strip().encode("utf-8")).decode("ascii")
    pos_val = "bottom" if position.lower().strip() == "bottom" else "top"

    ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationCore,PresentationFramework,WindowsBase

$imgPath = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{img_b64}'))
$outPath = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{out_b64}'))
$hookTxt = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{txt_b64}'))
$posMode = '{pos_val}'

$bmp = New-Object System.Windows.Media.Imaging.BitmapImage
$bmp.BeginInit()
$bmp.CacheOption = [System.Windows.Media.Imaging.BitmapCacheOption]::OnLoad
$bmp.UriSource = New-Object System.Uri($imgPath)
$bmp.EndInit()
$bmp.Freeze()

$w = [double]$bmp.PixelWidth
$h = [double]$bmp.PixelHeight

$dv = New-Object System.Windows.Media.DrawingVisual
$dc = $dv.RenderOpen()

# 1. Draw base image
$dc.DrawImage($bmp, (New-Object System.Windows.Rect(0, 0, $w, $h)))

# 2. Configure bold Indic/global font (Nirmala UI has crisp native Telugu/Hindi/Tamil/English shaping)
$tf = New-Object System.Windows.Media.Typeface(
    (New-Object System.Windows.Media.FontFamily('Nirmala UI')),
    [System.Windows.FontStyles]::Normal,
    [System.Windows.FontWeights]::ExtraBold,
    [System.Windows.FontStretches]::Normal
)

$maxTextW = $w * 0.82
$fontSize = [Math]::Max(34.0, [Math]::Round($w * 0.056))
$culture = [System.Globalization.CultureInfo]::InvariantCulture

# Shrink slightly if text wraps to > 2 lines
for ($attempt = 0; $attempt -lt 5; $attempt++) {{
    $ft = New-Object System.Windows.Media.FormattedText(
        $hookTxt, $culture, [System.Windows.FlowDirection]::LeftToRight,
        $tf, $fontSize, [System.Windows.Media.Brushes]::White, 1.0
    )
    $ft.MaxTextWidth = $maxTextW
    $ft.TextAlignment = [System.Windows.TextAlignment]::Center
    $ft.LineHeight = $fontSize * 1.28
    if ($ft.Height -le ($fontSize * 2.85)) {{ break }}
    $fontSize = $fontSize * 0.88
}}

$padX = $w * 0.055
$padY = $fontSize * 0.42
$boxW = [Math]::Min($w * 0.90, $ft.WidthIncludingTrailingWhitespace + ($padX * 2.0))
$boxH = $ft.Height + ($padY * 2.0)
$boxX = ($w - $boxW) / 2.0

# Place in Shorts-safe lower-middle band (completely clear of faces AND above YouTube Shorts bottom title bar)
# or very top edge if position == 'top'
if ($posMode -eq 'top') {{
    $boxY = $h * 0.03
}} else {{
    $boxY = $h * 0.73 - ($boxH / 2.0)
}}

$radius = [Math]::Min(28.0, $boxH * 0.28)
$rect = New-Object System.Windows.Rect($boxX, $boxY, $boxW, $boxH)

# 3. Soft drop shadow + dark translucent pill + vibrant gold/amber border
$shadowRect = New-Object System.Windows.Rect($boxX, ($boxY + 8.0), $boxW, $boxH)
$shadowBrush = New-Object System.Windows.Media.SolidColorBrush([System.Windows.Media.Color]::FromArgb(140, 0, 0, 0))
$dc.DrawRoundedRectangle($shadowBrush, $null, $shadowRect, $radius, $radius)

$bgBrush = New-Object System.Windows.Media.SolidColorBrush([System.Windows.Media.Color]::FromArgb(215, 16, 16, 22))
$borderBrush = New-Object System.Windows.Media.SolidColorBrush([System.Windows.Media.Color]::FromArgb(255, 255, 204, 0))
$borderPen = New-Object System.Windows.Media.Pen($borderBrush, [Math]::Max(3.0, $w * 0.0045))
$dc.DrawRoundedRectangle($bgBrush, $borderPen, $rect, $radius, $radius)

# 4. Crisp text geometry with subtle dark outline + bright warm-white fill
$textX = ($w - $maxTextW) / 2.0
$textY = $boxY + $padY
$geo = $ft.BuildGeometry((New-Object System.Windows.Point($textX, $textY)))
$outlinePen = New-Object System.Windows.Media.Pen([System.Windows.Media.Brushes]::Black, [Math]::Max(2.5, $fontSize * 0.06))
$outlinePen.LineJoin = [System.Windows.Media.PenLineJoin]::Round
$fillBrush = New-Object System.Windows.Media.SolidColorBrush([System.Windows.Media.Color]::FromRgb(255, 250, 235))
$dc.DrawGeometry($fillBrush, $outlinePen, $geo)
$dc.DrawGeometry($fillBrush, $null, $geo)

$dc.Close()

$rtb = New-Object System.Windows.Media.Imaging.RenderTargetBitmap([int]$w, [int]$h, 96, 96, [System.Windows.Media.PixelFormats]::Pbgra32)
$rtb.Render($dv)

$enc = New-Object System.Windows.Media.Imaging.PngBitmapEncoder
$enc.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($rtb))
$fs = [System.IO.File]::Open($outPath, [System.IO.FileMode]::Create)
try {{
    $enc.Save($fs)
}} finally {{
    $fs.Close()
}}
"""
    res = subprocess.run(
        ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        print(f"Warning: WPF thumbnail render failed, falling back to Pillow: {(res.stderr or res.stdout).strip()[:250]}", file=sys.stderr)
        return _render_thumbnail_pillow(image_path, hook_text, output_path, position=position)
    return output_path if output_path.exists() and output_path.stat().st_size > 0 else None


def render_curiosity_thumbnail(
    image_path: Path,
    output_path: Path,
    hook_text: str,
    *,
    video_format: str = "16:9",
    position: str = "bottom",
) -> Path | None:
    """Compatibility wrapper used by multi-language localized thumbnail generation."""
    _ = video_format
    return render_thumbnail(Path(image_path), hook_text, Path(output_path), position=position)


def main() -> int:
    parser = argparse.ArgumentParser(description="Burn a native-script curiosity hook onto a Shorts/Reels thumbnail.")
    parser.add_argument("--image", required=True, help="Source keyframe PNG/JPG.")
    parser.add_argument("--text", required=True, help="Curiosity hook question (Telugu, Hindi, Tamil, Japanese, English, etc.).")
    parser.add_argument("--out", default=None, help="Output PNG path (default: thumbnail.png next to --image).")
    parser.add_argument("--position", choices=["top", "bottom"], default="bottom", help="Banner placement (default: bottom lower-middle safe zone).")
    args = parser.parse_args()

    img_p = Path(args.image).expanduser()
    out_p = Path(args.out).expanduser() if args.out else (img_p.parent / "thumbnail.png")
    rendered = render_thumbnail(img_p, args.text, out_p, position=args.position)
    if not rendered:
        return 1
    print(f"Saved thumbnail: {rendered}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
