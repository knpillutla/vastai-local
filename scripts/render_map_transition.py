#!/usr/bin/env python3
"""Render broadcast-quality 1080p animated map-transition clips (Vox / Johnny Harris style)
for city tours, top-XX attractions, and country documentaries.

Features:
  - Real CartoDB Voyager / Dark Matter map tiles (cached locally, with stylized offline fallback)
  - Smooth ease-in-out camera pan & zoom from Stop K -> Stop K+1
  - Color-coded route progress for high CTR & retention:
      * Covered route & visited stops: solid emerald green (#22C55E) + numbered pins
      * Active next path animating live: glowing coral-orange (#FF6B35) animated line + pulsing arrival pin
      * Upcoming stops: subtle muted slate pins
  - Crisp callout badge at the top/bottom safe zone ("STOP 3 • CHARMINAR")
  - Encodes directly to 24fps H.264 MP4 + 48kHz stereo AAC audio matching LTX-2.5 clips for seamless concat.
"""

from __future__ import annotations

import math
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

TILE_SIZE = 256
TILE_CACHE_DIR = Path(tempfile.gettempdir()) / "vast_map_tiles"

# Colors (RGBA)
COLOR_COVERED = (34, 197, 94, 255)          # Emerald green (already covered)
COLOR_COVERED_GLOW = (34, 197, 94, 95)
COLOR_NEXT = (255, 107, 53, 255)            # Vibrant coral-orange (next path)
COLOR_NEXT_GLOW = (255, 107, 53, 120)
COLOR_UPCOMING = (148, 163, 184, 185)       # Muted slate (future stops)
COLOR_WHITE = (255, 255, 255, 255)
COLOR_DARK_BG = (15, 23, 42, 235)
COLOR_ACCENT_GOLD = (250, 204, 21, 255)


def _find_ffmpeg() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg  # type: ignore

        p = imageio_ffmpeg.get_ffmpeg_exe()
        if p and Path(p).exists():
            return p
    except Exception:
        pass
    return None


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            r"C:\Windows\Fonts\NirmalaB.ttf",
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            r"C:\Windows\Fonts\Nirmala.ttf",
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for fp in candidates:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _latlon_to_world_px(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    """Web Mercator projection to global pixel coordinates at integer `zoom`."""
    lat_clamped = max(-85.0511, min(85.0511, float(lat)))
    n = 2.0 ** zoom
    x = (float(lon) + 180.0) / 360.0 * n * TILE_SIZE
    lat_rad = math.radians(lat_clamped)
    y = (1.0 - math.log(math.tan(lat_rad) + 1.0 / math.cos(lat_rad)) / math.pi) / 2.0 * n * TILE_SIZE
    return x, y


def _choose_zoom(stops: list[dict], width: int, height: int) -> int:
    lats = [float(s["lat"]) for s in stops]
    lons = [float(s["lon"]) for s in stops]
    lat_span = max(lats) - min(lats)
    lon_span = max(lons) - min(lons)
    span = max(lat_span, lon_span, 0.015)
    # Pick zoom so all stops fit nicely with breathing room (supports city streets z=15 down to global/continental z=2)
    for z in range(15, 1, -1):
        x1, y1 = _latlon_to_world_px(max(lats), min(lons), z)
        x2, y2 = _latlon_to_world_px(min(lats), max(lons), z)
        if abs(x2 - x1) <= width * 0.62 and abs(y2 - y1) <= height * 0.56:
            return z
    return 2 if span > 25 else (4 if span > 10 else 11)


def _fetch_tile(z: int, x: int, y: int, style: str = "dark") -> Image.Image:
    n = 2 ** z
    x_wrap = x % n
    if y < 0 or y >= n:
        return Image.new("RGB", (TILE_SIZE, TILE_SIZE), (16, 24, 38))
    TILE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = TILE_CACHE_DIR / f"esri_{style}_{z}_{x_wrap}_{y}.png"
    if cache_file.exists() and cache_file.stat().st_size > 200:
        try:
            return Image.open(cache_file).convert("RGB")
        except Exception:
            pass

    # Free, zero-API-key, zero-watermark ArcGIS / OSM map tile servers
    if style == "voyager":
        urls = [
            f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x_wrap}",
            f"https://tile.openstreetmap.org/{z}/{x_wrap}/{y}.png",
        ]
    else:
        urls = [
            f"https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x_wrap}",
            f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x_wrap}",
        ]

    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "vast-cinema-studio/1.0 (documentary map renderer)"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                raw = resp.read()
            cache_file.write_bytes(raw)
            im = Image.open(cache_file).convert("RGB")
            if im.size != (TILE_SIZE, TILE_SIZE):
                im = im.resize((TILE_SIZE, TILE_SIZE), Image.Resampling.LANCZOS)
            return im
        except Exception:
            continue

    # Clean stylized dark cartographic fallback tile
    fallback = Image.new("RGB", (TILE_SIZE, TILE_SIZE), (18, 28, 44))
    d = ImageDraw.Draw(fallback)
    for g in range(0, TILE_SIZE, 64):
        d.line([(g, 0), (g, TILE_SIZE)], fill=(30, 45, 68), width=1)
        d.line([(0, g), (TILE_SIZE, g)], fill=(30, 45, 68), width=1)
    return fallback


def _build_base_map_canvas(
    stops: list[dict],
    zoom: int,
    width: int,
    height: int,
    style: str = "dark",
) -> tuple[Image.Image, float, float]:
    """Stitch map tiles covering all stops plus generous pan padding; return (canvas_rgb, origin_wx, origin_wy)."""
    pts = [_latlon_to_world_px(s["lat"], s["lon"], zoom) for s in stops]
    min_wx = min(p[0] for p in pts) - width * 0.75
    max_wx = max(p[0] for p in pts) + width * 0.75
    min_wy = min(p[1] for p in pts) - height * 0.75
    max_wy = max(p[1] for p in pts) + height * 0.75

    tx0 = int(math.floor(min_wx / TILE_SIZE))
    tx1 = int(math.floor(max_wx / TILE_SIZE))
    ty0 = int(math.floor(min_wy / TILE_SIZE))
    ty1 = int(math.floor(max_wy / TILE_SIZE))

    # Cap tile grid to keep memory & fetch fast
    max_tiles = 12
    if (tx1 - tx0 + 1) > max_tiles:
        mid = (tx0 + tx1) // 2
        tx0, tx1 = mid - max_tiles // 2, mid + max_tiles // 2
    if (ty1 - ty0 + 1) > max_tiles:
        mid = (ty0 + ty1) // 2
        ty0, ty1 = mid - max_tiles // 2, mid + max_tiles // 2

    canvas_w = (tx1 - tx0 + 1) * TILE_SIZE
    canvas_h = (ty1 - ty0 + 1) * TILE_SIZE
    canvas = Image.new("RGB", (canvas_w, canvas_h), (16, 24, 38))
    for tx in range(tx0, tx1 + 1):
        for ty in range(ty0, ty1 + 1):
            tile = _fetch_tile(zoom, tx, ty, style=style)
            canvas.paste(tile, ((tx - tx0) * TILE_SIZE, (ty - ty0) * TILE_SIZE))
    return canvas, tx0 * TILE_SIZE, ty0 * TILE_SIZE


def _ease_in_out(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def _draw_glowing_line(
    overlay: Image.Image,
    p1: tuple[float, float],
    p2: tuple[float, float],
    color: tuple[int, int, int, int],
    glow_color: tuple[int, int, int, int],
    width_px: int = 8,
) -> None:
    glow_layer = Image.new("RGBA", overlay.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow_layer)
    gd.line([p1, p2], fill=glow_color, width=width_px * 3)
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=width_px))
    overlay.alpha_composite(glow_layer)
    d = ImageDraw.Draw(overlay)
    d.line([p1, p2], fill=color, width=width_px)


def _draw_pin(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    number: int,
    label: str,
    fill_color: tuple[int, int, int, int],
    font_num: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    font_lbl: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    *,
    active_pulse: float = 0.0,
    show_label: bool = True,
) -> None:
    r = 22 if active_pulse > 0 else 17
    if active_pulse > 0:
        pr = r + int(28 * active_pulse)
        alpha = max(0, int(190 * (1.0 - active_pulse)))
        draw.ellipse(
            [x - pr, y - pr, x + pr, y + pr],
            outline=(fill_color[0], fill_color[1], fill_color[2], alpha),
            width=5,
        )
    draw.ellipse([x - r - 3, y - r - 3, x + r + 3, y + r + 3], fill=COLOR_WHITE)
    draw.ellipse([x - r, y - r, x + r, y + r], fill=fill_color)
    num_txt = str(number)
    nb = draw.textbbox((0, 0), num_txt, font=font_num)
    nw, nh = nb[2] - nb[0], nb[3] - nb[1]
    draw.text((x - nw / 2 - nb[0], y - nh / 2 - nb[1]), num_txt, font=font_num, fill=COLOR_WHITE)

    if show_label and label:
        lb = draw.textbbox((0, 0), label, font=font_lbl)
        lw, lh = lb[2] - lb[0], lb[3] - lb[1]
        pad_x, pad_y = 12, 6
        bx0 = x - lw / 2 - pad_x
        by0 = y - r - lh - pad_y * 2 - 8
        bx1 = x + lw / 2 + pad_x
        by1 = y - r - 8
        draw.rounded_rectangle([bx0, by0, bx1, by1], radius=10, fill=COLOR_DARK_BG, outline=fill_color, width=2)
        draw.text((bx0 + pad_x - lb[0], by0 + pad_y - lb[1]), label, font=font_lbl, fill=COLOR_WHITE)


def render_map_transition(
    stops: list[dict],
    target_index: int,
    output_mp4: Path,
    *,
    video_format: str = "long",
    resolution: str = "1080p",
    duration_sec: float = 2.6,
    fps: int = 24,
    map_style: str = "dark",
    tour_title: str = "",
) -> bool:
    """Render an animated map-hop clip leading into `stops[target_index]`.

    - Stops `0 .. target_index - 1` and segments between them render in COVERED color (emerald green).
    - The active segment `(target_index - 1) -> target_index` animates smoothly in NEXT-PATH color (coral-orange).
    - Future stops render as subtle muted pins so viewers see the full journey ahead.
    """
    if not stops or target_index < 0 or target_index >= len(stops):
        return False
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        return False

    if resolution == "720p":
        width, height = (768, 1280) if video_format == "short" else (1280, 768)
    else:
        width, height = (1088, 1920) if video_format == "short" else (1920, 1088)

    zoom = _choose_zoom(stops, width, height)
    base_canvas, orig_wx, orig_wy = _build_base_map_canvas(stops, zoom, width, height, style=map_style)
    world_pts = [_latlon_to_world_px(s["lat"], s["lon"], zoom) for s in stops]

    prev_idx = max(0, target_index - 1)
    start_wx, start_wy = world_pts[prev_idx]
    end_wx, end_wy = world_pts[target_index]
    if target_index == 0 and len(world_pts) > 1:
        # Intro map: start slightly zoomed out on route centroid, then glide onto Stop 1
        start_wx = sum(p[0] for p in world_pts) / len(world_pts)
        start_wy = sum(p[1] for p in world_pts) / len(world_pts)

    total_frames = max(12, int(round(duration_sec * fps)))
    font_num = _load_font(20, bold=True)
    font_lbl = _load_font(24 if video_format == "short" else 22, bold=True)
    font_banner = _load_font(44 if video_format == "short" else 42, bold=True)
    font_sub = _load_font(26 if video_format == "short" else 24, bold=False)
    font_legend = _load_font(20, bold=True)

    target_stop = stops[target_index]
    stop_name = str(target_stop.get("name") or f"Stop {target_index + 1}").strip()
    stop_sub = str(target_stop.get("subtitle") or "").strip()

    # Pipe raw RGB24 frames directly to ffmpeg (zero temp PNG disk overhead, super fast!)
    cmd = [
        ffmpeg, "-y", "-loglevel", "error",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{width}x{height}", "-pix_fmt", "rgb24", "-r", str(fps),
        "-i", "-",
        "-f", "lavfi", "-t", f"{duration_sec:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
        "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
        str(output_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    try:
        for f_idx in range(total_frames):
            t_raw = f_idx / max(1, total_frames - 1)
            # First 72% glides camera & draws active route line; final 28% holds with pulsing pin
            t_move = _ease_in_out(min(1.0, t_raw / 0.72))
            t_pulse = max(0.0, (t_raw - 0.65) / 0.35)

            cam_wx = start_wx + (end_wx - start_wx) * t_move
            cam_wy = start_wy + (end_wy - start_wy) * t_move

            # Crop viewport from stitched map canvas
            cx0 = int(round(cam_wx - orig_wx - width / 2.0))
            cy0 = int(round(cam_wy - orig_wy - height / 2.0))
            frame = Image.new("RGB", (width, height), (16, 24, 38))
            src_x0 = max(0, cx0)
            src_y0 = max(0, cy0)
            src_x1 = min(base_canvas.width, cx0 + width)
            src_y1 = min(base_canvas.height, cy0 + height)
            if src_x1 > src_x0 and src_y1 > src_y0:
                crop = base_canvas.crop((src_x0, src_y0, src_x1, src_y1))
                frame.paste(crop, (src_x0 - cx0, src_y0 - cy0))

            overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            screen_pts = [(p[0] - orig_wx - cx0, p[1] - orig_wy - cy0) for p in world_pts]

            # 1) Draw already COVERED route segments in emerald green
            for i in range(max(0, target_index - 1)):
                _draw_glowing_line(overlay, screen_pts[i], screen_pts[i + 1], COLOR_COVERED, COLOR_COVERED_GLOW, width_px=8)

            # 2) Draw ACTIVE NEXT-PATH segment animating live in vibrant coral-orange
            if target_index > 0:
                p_from = screen_pts[target_index - 1]
                p_to = screen_pts[target_index]
                cur_x = p_from[0] + (p_to[0] - p_from[0]) * t_move
                cur_y = p_from[1] + (p_to[1] - p_from[1]) * t_move
                _draw_glowing_line(overlay, p_from, (cur_x, cur_y), COLOR_NEXT, COLOR_NEXT_GLOW, width_px=9)
                # Glowing head dot traveling along the path
                d_dot = ImageDraw.Draw(overlay)
                d_dot.ellipse([cur_x - 10, cur_y - 10, cur_x + 10, cur_y + 10], fill=COLOR_ACCENT_GOLD, outline=COLOR_WHITE, width=3)

            draw = ImageDraw.Draw(overlay)

            # 3) Draw pins: future (muted) -> covered (green) -> active destination (coral-orange + pulse)
            for idx, (sx, sy) in enumerate(screen_pts):
                if idx > target_index:
                    _draw_pin(
                        draw, sx, sy, idx + 1, str(stops[idx].get("name") or ""),
                        COLOR_UPCOMING, font_num, font_lbl, show_label=False,
                    )
            for idx, (sx, sy) in enumerate(screen_pts):
                if idx < target_index:
                    _draw_pin(
                        draw, sx, sy, idx + 1, str(stops[idx].get("name") or ""),
                        COLOR_COVERED, font_num, font_lbl, show_label=(idx == target_index - 1),
                    )
            tx_s, ty_s = screen_pts[target_index]
            _draw_pin(
                draw, tx_s, ty_s, target_index + 1, stop_name,
                COLOR_NEXT, font_num, font_lbl, active_pulse=t_pulse, show_label=True,
            )

            # 4) Top progress bar + high-CTR callout banner (safe zone clear of Shorts UI)
            banner_y = int(height * 0.08) if video_format == "short" else int(height * 0.05)
            header_text = f"STOP {target_index + 1} / {len(stops)}  •  {stop_name.upper()}"
            hb = draw.textbbox((0, 0), header_text, font=font_banner)
            hw, hh = hb[2] - hb[0], hb[3] - hb[1]
            sub_h = 0
            sw = 0
            if stop_sub:
                sb = draw.textbbox((0, 0), stop_sub, font=font_sub)
                sw, sub_h = sb[2] - sb[0], (sb[3] - sb[1]) + 10
            box_w = min(width - 64, max(hw, sw) + 64)
            box_h = hh + sub_h + 36
            bx0 = (width - box_w) // 2
            draw.rounded_rectangle(
                [bx0, banner_y, bx0 + box_w, banner_y + box_h],
                radius=18,
                fill=COLOR_DARK_BG,
                outline=COLOR_NEXT,
                width=4,
            )
            draw.text(
                (bx0 + (box_w - hw) / 2 - hb[0], banner_y + 16 - hb[1]),
                header_text,
                font=font_banner,
                fill=COLOR_WHITE,
            )
            if stop_sub:
                sb = draw.textbbox((0, 0), stop_sub, font=font_sub)
                draw.text(
                    (bx0 + (box_w - sw) / 2 - sb[0], banner_y + 16 + hh + 10 - sb[1]),
                    stop_sub,
                    font=font_sub,
                    fill=COLOR_ACCENT_GOLD,
                )

            # 5) Compact legend pill (Covered = Green, Next Route = Coral-Orange)
            leg_y = int(height * 0.78) if video_format == "short" else int(height * 0.87)
            leg_w, leg_h = 440, 48
            lx0 = (width - leg_w) // 2
            draw.rounded_rectangle([lx0, leg_y, lx0 + leg_w, leg_y + leg_h], radius=14, fill=COLOR_DARK_BG, outline=(71, 85, 105, 220), width=2)
            draw.ellipse([lx0 + 22, leg_y + 16, lx0 + 38, leg_y + 32], fill=COLOR_COVERED)
            draw.text((lx0 + 48, leg_y + 12), "COVERED", font=font_legend, fill=COLOR_WHITE)
            draw.ellipse([lx0 + 218, leg_y + 16, lx0 + 234, leg_y + 32], fill=COLOR_NEXT)
            draw.text((lx0 + 244, leg_y + 12), "NEXT STOP", font=font_legend, fill=COLOR_WHITE)

            out_img = Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")
            proc.stdin.write(out_img.tobytes())
    finally:
        proc.stdin.close()
        proc.wait(timeout=60)

    return proc.returncode == 0 and output_mp4.exists() and output_mp4.stat().st_size > 0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometers between two GPS coordinates."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return round(2.0 * r * math.asin(min(1.0, math.sqrt(a))), 2)


def format_gps_coords(lat: float, lon: float) -> str:
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return f"{abs(lat):.4f}° {ns}, {abs(lon):.4f}° {ew}"


def build_google_maps_itinerary_links(stops: list[dict]) -> list[tuple[str, str]]:
    """Build clickable Google Maps multi-stop route URLs (grouped by day if > 9 stops) from verified GPS coords."""
    import urllib.parse

    valid = [s for s in stops if s.get("lat") is not None and s.get("lon") is not None]
    if len(valid) < 2:
        return []

    def _make_url(chunk: list[dict]) -> str:
        origin = f"{float(chunk[0]['lat']):.5f},{float(chunk[0]['lon']):.5f}"
        dest = f"{float(chunk[-1]['lat']):.5f},{float(chunk[-1]['lon']):.5f}"
        params: dict[str, str] = {"api": "1", "origin": origin, "destination": dest, "travelmode": "driving"}
        if len(chunk) > 2:
            wps = "|".join(f"{float(s['lat']):.5f},{float(s['lon']):.5f}" for s in chunk[1:-1][:9])
            params["waypoints"] = wps
        return "https://www.google.com/maps/dir/?" + urllib.parse.urlencode(params, safe=",|")

    # Single unified route link if <= 10 stops; otherwise split cleanly by Day (or 9-stop legs)
    if len(valid) <= 10:
        return [("Complete Google Maps Route", _make_url(valid))]

    by_day: dict[int, list[dict]] = {}
    for s in valid:
        d = int(s.get("day") or 1)
        by_day.setdefault(d, []).append(s)
    links: list[tuple[str, str]] = []
    if len(by_day) > 1:
        for d in sorted(by_day):
            if len(by_day[d]) >= 2:
                links.append((f"Day {d} Google Maps Route", _make_url(by_day[d])))
    else:
        for i in range(0, len(valid) - 1, 9):
            chunk = valid[i : i + 10]
            if len(chunk) >= 2:
                links.append((f"Route Part {len(links) + 1}", _make_url(chunk)))
    return links


def recommend_transport(km: float, custom: str = "") -> str:
    """Return recommended & available transport modes based on route distance."""
    if custom and custom.strip():
        return custom.strip()
    if km <= 0.05:
        return "Starting Point"
    if km < 0.9:
        return f"Walk (~{max(2, int(round(km * 13)))} min)"
    if km < 4.0:
        return "Auto / Cab / Walk"
    if km < 22.0:
        return "Metro / Cab / Auto"
    if km < 90.0:
        return "Cab / Local Train / Bus"
    if km < 450.0:
        return "Train / Highway Drive"
    return "Flight / High-Speed Rail"


def render_lower_third_png(
    title_text: str,
    gps_text: str,
    route_text: str,
    dest_png: Path,
    *,
    card_w: int = 860,
    card_h: int = 132,
) -> bool:
    """Render a crisp Netflix-style transparent lower-third PNG with native Indic/CJK shaping via WPF DirectWrite."""
    dest_png.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        import base64

        t_b64 = base64.b64encode(title_text.encode("utf-8")).decode("ascii")
        g_b64 = base64.b64encode(gps_text.encode("utf-8")).decode("ascii")
        r_b64 = base64.b64encode(route_text.encode("utf-8")).decode("ascii")
        out_str = str(dest_png).replace("'", "''")
        ps_script = f"""
Add-Type -AssemblyName PresentationCore, PresentationFramework, WindowsBase
$tText = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{t_b64}'))
$gText = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{g_b64}'))
$rText = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{r_b64}'))
$w = {card_w}; $h = {card_h}
$dv = New-Object System.Windows.Media.DrawingVisual
$dc = $dv.RenderOpen()
$bgColor = [System.Windows.Media.Color]::FromArgb(225, 10, 14, 24)
$bgBrush = New-Object System.Windows.Media.SolidColorBrush $bgColor
$borderColor = [System.Windows.Media.Color]::FromArgb(165, 255, 255, 255)
$borderPen = New-Object System.Windows.Media.Pen ((New-Object System.Windows.Media.SolidColorBrush $borderColor), 2.0)
$dc.DrawRoundedRectangle($bgBrush, $borderPen, (New-Object System.Windows.Rect(2, 2, $w - 4, $h - 4)), 16, 16)
$accentColor = [System.Windows.Media.Color]::FromRgb(255, 107, 53)
$accentBrush = New-Object System.Windows.Media.SolidColorBrush $accentColor
$dc.DrawRoundedRectangle($accentBrush, $null, (New-Object System.Windows.Rect(14, 16, 7, $h - 32)), 3, 3)

$tfBold = New-Object System.Windows.Media.Typeface (New-Object System.Windows.Media.FontFamily('Nirmala UI, Segoe UI')), ([System.Windows.FontStyles]::Normal), ([System.Windows.FontWeights]::Bold), ([System.Windows.FontStretches]::Normal)
$tfReg = New-Object System.Windows.Media.Typeface (New-Object System.Windows.Media.FontFamily('Nirmala UI, Segoe UI')), ([System.Windows.FontStyles]::Normal), ([System.Windows.FontWeights]::SemiBold), ([System.Windows.FontStretches]::Normal)
$white = [System.Windows.Media.Brushes]::White
$gold = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(250, 204, 21))
$muted = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(203, 213, 225))

$ftTitle = New-Object System.Windows.Media.FormattedText($tText, [System.Globalization.CultureInfo]::InvariantCulture, [System.Windows.FlowDirection]::LeftToRight, $tfBold, 34, $white, 1.0)
$ftTitle.MaxTextWidth = $w - 50
$ftTitle.MaxLineCount = 1
$ftTitle.Trimming = [System.Windows.TextTrimming]::CharacterEllipsis
$dc.DrawText($ftTitle, (New-Object System.Windows.Point(34, 14)))

$ftRoute = New-Object System.Windows.Media.FormattedText($rText, [System.Globalization.CultureInfo]::InvariantCulture, [System.Windows.FlowDirection]::LeftToRight, $tfReg, 21, $gold, 1.0)
$ftRoute.MaxTextWidth = $w - 50
$ftRoute.MaxLineCount = 1
$dc.DrawText($ftRoute, (New-Object System.Windows.Point(34, 60)))

$ftGps = New-Object System.Windows.Media.FormattedText($gText, [System.Globalization.CultureInfo]::InvariantCulture, [System.Windows.FlowDirection]::LeftToRight, $tfReg, 18, $muted, 1.0)
$ftGps.MaxTextWidth = $w - 50
$ftGps.MaxLineCount = 1
$dc.DrawText($ftGps, (New-Object System.Windows.Point(34, 92)))

$dc.Close()
$rtb = New-Object System.Windows.Media.Imaging.RenderTargetBitmap($w, $h, 96, 96, [System.Windows.Media.PixelFormats]::Pbgra32)
$rtb.Render($dv)
$enc = New-Object System.Windows.Media.Imaging.PngBitmapEncoder
$enc.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($rtb))
$fs = [System.IO.File]::Open('{out_str}', [System.IO.FileMode]::Create)
$enc.Save($fs)
$fs.Close()
"""
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
                check=True,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=30,
            )
            if dest_png.exists() and dest_png.stat().st_size > 0:
                return True
        except Exception:
            pass

    # Fallback Pillow renderer
    im = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([2, 2, card_w - 2, card_h - 2], radius=16, fill=(11, 15, 25, 215), outline=(255, 255, 255, 120), width=2)
    d.rounded_rectangle([14, 16, 21, card_h - 16], radius=3, fill=COLOR_NEXT)
    d.text((34, 16), title_text, font=_load_font(32, True), fill=COLOR_WHITE)
    d.text((34, 62), route_text, font=_load_font(20, True), fill=COLOR_ACCENT_GOLD)
    d.text((34, 94), gps_text, font=_load_font(18, False), fill=(203, 213, 225, 255))
    im.save(dest_png, format="PNG")
    return dest_png.exists()


def render_pip_map_clip(
    stops: list[dict],
    target_index: int,
    output_mp4: Path,
    *,
    card_w: int = 460,
    card_h: int = 300,
    duration_sec: float = 4.0,
    fps: int = 24,
    map_style: str = "dark",
) -> bool:
    """Render a compact animated Picture-in-Picture (PiP) mini-map showing the full route,
    covered green path, live animating coral-orange path, and distance in km + miles."""
    if not stops or target_index < 0 or target_index >= len(stops):
        return False
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        return False

    zoom = _choose_zoom(stops, card_w, card_h)
    base_canvas, orig_wx, orig_wy = _build_base_map_canvas(stops, zoom, card_w, card_h, style=map_style)
    world_pts = [_latlon_to_world_px(s["lat"], s["lon"], zoom) for s in stops]
    # Center on full route centroid so viewers ALWAYS see the complete journey on the mini-map!
    cam_wx = sum(p[0] for p in world_pts) / len(world_pts)
    cam_wy = sum(p[1] for p in world_pts) / len(world_pts)
    cx0 = int(round(cam_wx - orig_wx - card_w / 2.0))
    cy0 = int(round(cam_wy - orig_wy - card_h / 2.0))

    bg_frame = Image.new("RGB", (card_w, card_h), (16, 24, 38))
    src_x0, src_y0 = max(0, cx0), max(0, cy0)
    src_x1, src_y1 = min(base_canvas.width, cx0 + card_w), min(base_canvas.height, cy0 + card_h)
    if src_x1 > src_x0 and src_y1 > src_y0:
        bg_frame.paste(base_canvas.crop((src_x0, src_y0, src_x1, src_y1)), (src_x0 - cx0, src_y0 - cy0))

    screen_pts = [(p[0] - orig_wx - cx0, p[1] - orig_wy - cy0) for p in world_pts]
    font_num = _load_font(15, bold=True)
    font_pill = _load_font(15, bold=True)

    # Distance pill text
    if target_index > 0:
        km = haversine_km(stops[target_index - 1]["lat"], stops[target_index - 1]["lon"], stops[target_index]["lat"], stops[target_index]["lon"])
        mi = km * 0.621371
        dist_label = f"ROUTE {target_index}->{target_index + 1}  •  {km:.1f} km / {mi:.1f} mi"
    else:
        total_km = sum(
            haversine_km(stops[i]["lat"], stops[i]["lon"], stops[i + 1]["lat"], stops[i + 1]["lon"])
            for i in range(len(stops) - 1)
        )
        dist_label = f"FULL TOUR  •  {total_km:.1f} km / {total_km * 0.621371:.1f} mi"

    total_frames = max(12, int(round(duration_sec * fps)))
    cmd = [
        ffmpeg, "-y", "-nostdin", "-loglevel", "error",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{card_w}x{card_h}", "-pix_fmt", "rgb24", "-r", str(fps),
        "-i", "-",
        "-c:v", "libx264", "-crf", "18", "-preset", "fast", "-pix_fmt", "yuv420p",
        str(output_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for f_idx in range(total_frames):
            t_raw = f_idx / max(1, total_frames - 1)
            t_move = _ease_in_out(min(1.0, t_raw / 0.55))
            t_pulse = (t_raw * 2.0) % 1.0

            overlay = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
            # Upcoming route faint guide
            d_up = ImageDraw.Draw(overlay)
            for i in range(target_index, len(screen_pts) - 1):
                d_up.line([screen_pts[i], screen_pts[i + 1]], fill=(148, 163, 184, 110), width=3)
            # Covered segments (emerald green)
            for i in range(max(0, target_index - 1)):
                _draw_glowing_line(overlay, screen_pts[i], screen_pts[i + 1], COLOR_COVERED, COLOR_COVERED_GLOW, width_px=5)
            # Active animating segment (coral-orange)
            if target_index > 0:
                p1, p2 = screen_pts[target_index - 1], screen_pts[target_index]
                cx = p1[0] + (p2[0] - p1[0]) * t_move
                cy = p1[1] + (p2[1] - p1[1]) * t_move
                _draw_glowing_line(overlay, p1, (cx, cy), COLOR_NEXT, COLOR_NEXT_GLOW, width_px=6)

            draw = ImageDraw.Draw(overlay)
            for idx, (sx, sy) in enumerate(screen_pts):
                col = COLOR_COVERED if idx < target_index else (COLOR_NEXT if idx == target_index else COLOR_UPCOMING)
                r = 14 if idx == target_index else 11
                if idx == target_index:
                    pr = r + int(16 * t_pulse)
                    alpha = max(0, int(190 * (1.0 - t_pulse)))
                    draw.ellipse([sx - pr, sy - pr, sx + pr, sy + pr], outline=(255, 107, 53, alpha), width=3)
                draw.ellipse([sx - r - 2, sy - r - 2, sx + r + 2, sy + r + 2], fill=COLOR_WHITE)
                draw.ellipse([sx - r, sy - r, sx + r, sy + r], fill=col)
                nt = str(idx + 1)
                nb = draw.textbbox((0, 0), nt, font=font_num)
                draw.text((sx - (nb[2] - nb[0]) / 2 - nb[0], sy - (nb[3] - nb[1]) / 2 - nb[1]), nt, font=font_num, fill=COLOR_WHITE)

            # Top distance strip + crisp border
            draw.rectangle([0, 0, card_w, 34], fill=(11, 15, 25, 225))
            draw.text((12, 8), dist_label, font=font_pill, fill=COLOR_ACCENT_GOLD)
            draw.rectangle([1, 1, card_w - 2, card_h - 2], outline=(255, 107, 53, 210), width=3)

            out_im = Image.alpha_composite(bg_frame.convert("RGBA"), overlay).convert("RGB")
            proc.stdin.write(out_im.tobytes())
    finally:
        proc.stdin.close()
        proc.wait(timeout=60)
    return proc.returncode == 0 and output_mp4.exists() and output_mp4.stat().st_size > 0


def apply_documentary_overlays(
    scene_mp4: Path,
    output_mp4: Path,
    stops: list[dict],
    target_index: int,
    *,
    localized_title: str = "",
    video_format: str = "long",
    map_style: str = "dark",
) -> bool:
    """Composite PiP animated mini-map (top-right) + localized lower-third GPS/distance/transport card (bottom-left)
    directly onto a documentary scene MP4."""
    if not scene_mp4.exists() or target_index < 0 or target_index >= len(stops):
        return False
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        return False

    # Probe scene dimensions & duration
    probe = subprocess.run([ffmpeg, "-i", str(scene_mp4)], capture_output=True, text=True, check=False)
    log = probe.stderr or ""
    dim_m = re.search(r"Video:.*?,\s*(\d{3,4})x(\d{3,4})", log)
    dur_m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", log)
    vid_w, vid_h = (int(dim_m.group(1)), int(dim_m.group(2))) if dim_m else ((1088, 1920) if video_format == "short" else (1920, 1088))
    vid_dur = (int(dur_m.group(1)) * 3600 + int(dur_m.group(2)) * 60 + float(dur_m.group(3))) if dur_m else 7.0

    is_short = vid_h > vid_w
    card_w, card_h = (360, 240) if is_short else (440, 280)
    lt_w, lt_h = (min(vid_w - 64, 960), 132) if is_short else (min(vid_w - 560, 900), 132)

    stop = stops[target_index]
    display_name = (localized_title or str(stop.get("name") or f"Stop {target_index + 1}")).strip()
    title_line = f"#{target_index + 1}  {display_name}"
    gps_line = f"GPS: {format_gps_coords(stop['lat'], stop['lon'])}"
    if target_index > 0:
        km = haversine_km(stops[target_index - 1]["lat"], stops[target_index - 1]["lon"], stop["lat"], stop["lon"])
        mi = km * 0.621371
        trans = recommend_transport(km, str(stop.get("transport") or ""))
        route_line = f"{km:.1f} km ({mi:.1f} mi) from Stop {target_index}  •  {trans}"
    else:
        total_km = sum(
            haversine_km(stops[i]["lat"], stops[i]["lon"], stops[i + 1]["lat"], stops[i + 1]["lon"])
            for i in range(len(stops) - 1)
        )
        route_line = f"Tour Start  •  Full Route: {total_km:.1f} km ({total_km * 0.621371:.1f} mi)"

    work_dir = scene_mp4.parent
    pip_mp4 = work_dir / f"_pip_map_{target_index:02d}.mp4"
    lt_png = work_dir / f"_lower_third_{target_index:02d}_{abs(hash(display_name)) % 10000}.png"

    try:
        ok_pip = render_pip_map_clip(
            stops, target_index, pip_mp4,
            card_w=card_w, card_h=card_h, duration_sec=min(vid_dur, 6.0), map_style=map_style,
        )
        ok_lt = render_lower_third_png(title_line, gps_line, route_line, lt_png, card_w=lt_w, card_h=lt_h)
        if not ok_pip or not ok_lt:
            return False

        # Safe-zone coordinates
        pip_x = vid_w - card_w - (28 if is_short else 36)
        pip_y = 120 if is_short else 32
        lt_x = (vid_w - lt_w) // 2 if is_short else 36
        lt_y = vid_h - lt_h - (320 if is_short else 42)

        # Broadcast-grade timed overlay (National Geographic / Vox style):
        # - GPS PiP map fades IN at 0.2s, animates route to destination, then fades OUT cleanly at ~3.2s (eof_action=pass)
        # - Localized lower-third fades IN at 0.25s, holds ~3s while narrator introduces the stop, then fades OUT at ~3.65s
        # - Remainder of the scene is 100% clean, unobstructed 1080p cinema!
        fc = (
            f"[1:v]format=rgba,colorchannelmixer=aa=0.92,"
            f"fade=t=in:st=0:d=0.35:alpha=1,fade=t=out:st=2.55:d=0.45:alpha=1,"
            f"setpts=PTS+0.2/TB[pip];"
            f"[2:v]format=rgba,fade=t=in:st=0.25:d=0.35:alpha=1,fade=t=out:st=3.2:d=0.45:alpha=1[lt];"
            f"[0:v][pip]overlay={pip_x}:{pip_y}:eof_action=pass:enable='between(t,0.2,3.3)'[v1];"
            f"[v1][lt]overlay={lt_x}:{lt_y}:eof_action=pass:enable='between(t,0.25,3.7)'[vout]"
        )
        subprocess.run(
            [
                ffmpeg, "-y", "-nostdin", "-loglevel", "error",
                "-i", str(scene_mp4),
                "-i", str(pip_mp4),
                "-loop", "1", "-t", "3.8", "-i", str(lt_png),
                "-filter_complex", fc,
                "-map", "[vout]", "-map", "0:a?",
                "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-pix_fmt", "yuv420p",
                "-c:a", "copy", "-movflags", "+faststart",
                str(output_mp4),
            ],
            check=True,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=180,
        )
        return output_mp4.exists() and output_mp4.stat().st_size > 0
    finally:
        pip_mp4.unlink(missing_ok=True)
        lt_png.unlink(missing_ok=True)


if __name__ == "__main__":
    # Quick local self-test: render a sample Hyderabad City Tour map transition
    sample_stops = [
        {"name": "Charminar", "subtitle": "Historic 1591 Old City Icon", "lat": 17.3616, "lon": 78.4747},
        {"name": "Golconda Fort", "subtitle": "Ancient Diamond Citadel", "lat": 17.3833, "lon": 78.4011},
        {"name": "Hussain Sagar", "subtitle": "Heart-Shaped Lake & Buddha Statue", "lat": 17.4239, "lon": 78.4738},
    ]
    out_file = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("test_map_transition.mp4")
    fmt = sys.argv[2] if len(sys.argv) > 2 else "short"
    ok = render_map_transition(sample_stops, 2, out_file, video_format=fmt, resolution="1080p")
    print("MAP_RENDER_OK:" if ok else "MAP_RENDER_FAILED:", out_file)
