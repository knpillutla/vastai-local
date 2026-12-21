#!/usr/bin/env python3
"""Render a high-CTR YouTube Shorts / Reels thumbnail with a native-script curiosity hook banner (Windows DirectWrite)."""

from __future__ import annotations

import argparse
import base64
import subprocess
import sys
from pathlib import Path


def render_thumbnail(
    image_path: Path,
    hook_text: str,
    output_path: Path,
    *,
    position: str = "bottom",
) -> Path | None:
    """Burn a bold curiosity-question banner onto `image_path` -> `output_path` using native DirectWrite shaping."""
    if not image_path.exists() or not hook_text.strip():
        return None
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Pass UTF-8 strings via base64 so Telugu/Hindi/Tamil/Japanese characters never mangle across PowerShell CLI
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
        print(f"Warning: thumbnail render failed: {(res.stderr or res.stdout).strip()[:400]}", file=sys.stderr)
        return None
    return output_path if output_path.exists() and output_path.stat().st_size > 0 else None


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
