#!/usr/bin/env python3
"""
Render OpenAV1 GDS-II chip layout to beautiful PNG images.

Uses gdstk to read the GDS and OpenCV to rasterize polygons at high speed.
Produces multiple render presets and resolutions for README/social media.

Usage:
    python scripts/render_chip.py [--preset all|blueprint|neon|full|silicon] [--size 4096]
"""

import argparse
import time
import sys
import os
import numpy as np
import cv2
import gdstk

# ── GDS file path ──────────────────────────────────────────────────────
GDS_PATH = "synth/runs/RUN_2026-02-17_00-52-27/final/gds/openav1_v2_synth_top.gds"

# ── SkyWater 130nm layer mapping ───────────────────────────────────────
# Layer/datatype → name
LAYER_NAMES = {
    (67, 20): "li1",       # local interconnect
    (67, 44): "li1_pin",
    (68, 20): "met1",      # metal 1
    (68, 44): "met1_pin",
    (69, 16): "met2_label",
    (69, 20): "met2",      # metal 2
    (69, 44): "met2_pin",
    (70, 16): "met3_label",
    (70, 20): "met3",      # metal 3
    (70, 44): "met3_pin",
    (71, 16): "met4_label",
    (71, 20): "met4",      # metal 4
    (71, 44): "met4_pin",
    (72, 16): "met5_label",
    (72, 20): "met5",      # metal 5
}

# ── Color presets (BGR format for OpenCV) ──────────────────────────────
# Each preset maps (layer, datatype) → (B, G, R, alpha_0_to_1)

def preset_blueprint():
    """met1 (blue) + met2 (magenta) — dense routing pattern."""
    return {
        (68, 20): (255, 100, 0, 0.6),     # met1 - bright blue
        (69, 20): (140, 0, 255, 0.7),      # met2 - magenta/pink
    }, "blueprint"

def preset_neon():
    """met3 + met4 + met5 — power grid, clean geometric look."""
    return {
        (70, 20): (100, 255, 50, 0.8),     # met3 - green
        (71, 20): (0, 200, 255, 0.9),      # met4 - gold/yellow
        (72, 20): (0, 100, 255, 1.0),      # met5 - orange
    }, "neon"

def preset_full():
    """All metal layers, lower metals more transparent."""
    return {
        (67, 20): (100, 80, 50, 0.15),     # li1 - dim teal
        (68, 20): (255, 100, 0, 0.25),     # met1 - blue, very transparent
        (69, 20): (140, 0, 255, 0.35),     # met2 - magenta
        (70, 20): (100, 255, 50, 0.55),    # met3 - green
        (71, 20): (0, 200, 255, 0.75),     # met4 - gold
        (72, 20): (0, 100, 255, 1.0),      # met5 - orange
    }, "full"

def preset_silicon():
    """li1 + met1 — local interconnect and first metal."""
    return {
        (67, 20): (180, 140, 80, 0.5),     # li1 - warm teal
        (68, 20): (255, 140, 30, 0.6),     # met1 - bright blue
    }, "silicon"

def preset_cyber():
    """Cyberpunk palette — all metals in neon colors, dim lower metals."""
    return {
        (67, 20): (100, 40, 20, 0.06),     # li1 - barely visible texture
        (68, 20): (220, 50, 0, 0.10),      # met1 - faint blue haze
        (69, 20): (200, 0, 180, 0.35),     # met2 - purple
        (70, 20): (50, 255, 100, 0.85),    # met3 - neon green
        (71, 20): (0, 240, 255, 0.95),     # met4 - cyan-gold
        (72, 20): (80, 80, 255, 1.0),      # met5 - hot red
    }, "cyber"

def preset_fire():
    """Fire palette — warm gradient from deep red to bright gold."""
    return {
        (67, 20): (15, 10, 50, 0.05),      # li1 - deep dark red hint
        (68, 20): (0, 20, 140, 0.10),      # met1 - dark red haze
        (69, 20): (0, 50, 220, 0.4),       # met2 - orange-red
        (70, 20): (0, 160, 255, 0.8),      # met3 - bright orange
        (71, 20): (0, 220, 255, 0.9),      # met4 - gold
        (72, 20): (140, 255, 255, 1.0),    # met5 - bright yellow-white
    }, "fire"

def preset_vivid():
    """Vivid palette — met2 through met5, high contrast multicolor."""
    return {
        (69, 20): (255, 50, 120, 0.3),     # met2 - blue-teal background texture
        (70, 20): (80, 255, 50, 0.8),      # met3 - neon green routing
        (71, 20): (0, 180, 255, 0.95),     # met4 - warm gold grid
        (72, 20): (50, 100, 255, 1.0),     # met5 - orange-red power rails
    }, "vivid"

PRESETS = {
    "blueprint": preset_blueprint,
    "neon": preset_neon,
    "full": preset_full,
    "silicon": preset_silicon,
    "cyber": preset_cyber,
    "fire": preset_fire,
    "vivid": preset_vivid,
}



def add_glow(img, radius=15, strength=0.25):
    """Add a subtle bloom/glow effect."""
    blurred = cv2.GaussianBlur(img, (0, 0), radius)
    result = img + blurred * strength
    return np.clip(result, 0, 255).astype(np.uint8)


def add_vignette(img, strength=0.4):
    """Add a subtle vignette (darken edges)."""
    h, w = img.shape[:2]
    Y, X = np.ogrid[:h, :w]
    cx, cy = w / 2, h / 2
    # Normalized distance from center (0 at center, ~1 at corners)
    dist = np.sqrt((X - cx) ** 2 + (Y - cy) ** 2) / np.sqrt(cx ** 2 + cy ** 2)
    # Vignette mask: 1 at center, dims towards edges
    mask = 1.0 - strength * dist ** 2
    mask = np.clip(mask, 0, 1).astype(np.float32)
    return (img.astype(np.float32) * mask[:, :, np.newaxis]).astype(np.uint8)



def render_layer_arrays(canvas, poly_arrays, bbox, img_size, color_bgra):
    """Rasterize polygon arrays onto the canvas using screen blending."""
    (x0, y0), (x1, y1) = bbox
    w = x1 - x0
    h = y1 - y0
    scale = (img_size - 1) / max(w, h)
    ox = (img_size - w * scale) / 2.0
    oy = (img_size - h * scale) / 2.0

    b, g, r, alpha = color_bgra

    # Render layer as a mask (white on black)
    layer_mask = np.zeros((img_size, img_size), dtype=np.uint8)

    batch = []
    batch_limit = 50000

    for poly in poly_arrays:
        pts = poly.points if hasattr(poly, 'points') else poly
        px = ((pts[:, 0] - x0) * scale + ox).astype(np.int32)
        py = (img_size - 1 - ((pts[:, 1] - y0) * scale + oy)).astype(np.int32)
        batch.append(np.column_stack([px, py]))

        if len(batch) >= batch_limit:
            cv2.fillPoly(layer_mask, batch, 255)
            batch = []

    if batch:
        cv2.fillPoly(layer_mask, batch, 255)

    # Create colored layer: mask * color * alpha
    mask_f = (layer_mask.astype(np.float32) / 255.0) * alpha
    layer_color = np.zeros((img_size, img_size, 3), dtype=np.float32)
    layer_color[:, :, 0] = mask_f * b
    layer_color[:, :, 1] = mask_f * g
    layer_color[:, :, 2] = mask_f * r

    # Screen blend: 1 - (1 - base/255) * (1 - layer/255), scaled back to 0-255
    base_norm = canvas / 255.0
    layer_norm = layer_color / 255.0
    blended = 1.0 - (1.0 - base_norm) * (1.0 - layer_norm)
    canvas[:] = blended * 255.0


def load_and_cache_polygons(gds_path, all_layers):
    """Load GDS once and flatten polygons for all needed layers."""
    print(f"Loading GDS: {gds_path}")
    t0 = time.time()
    lib = gdstk.read_gds(gds_path)
    print(f"  Loaded in {time.time() - t0:.1f}s ({len(lib.cells)} cells)")

    top_cells = lib.top_level()
    if not top_cells:
        print("ERROR: No top-level cell found!")
        sys.exit(1)
    cell = top_cells[0]
    bbox = cell.bounding_box()
    print(f"  Top cell: {cell.name}")
    print(f"  Die size: {bbox[1][0] - bbox[0][0]:.0f} x {bbox[1][1] - bbox[0][1]:.0f} um")

    print("  Flattening polygons for all layers...")
    cache = {}
    for layer, dt in sorted(all_layers):
        t1 = time.time()
        polys = cell.get_polygons(layer=layer, datatype=dt)
        cache[(layer, dt)] = polys
        lname = LAYER_NAMES.get((layer, dt), f"{layer}/{dt}")
        print(f"    {lname}: {len(polys)} polygons ({time.time() - t1:.1f}s)")

    return bbox, cache


def render_from_cache(bbox, poly_cache, preset_name, img_size):
    """Render a preset using cached polygons."""
    layer_colors, name = PRESETS[preset_name]()

    canvas = np.zeros((img_size, img_size, 3), dtype=np.float32)

    for key in sorted(layer_colors.keys()):
        if key not in poly_cache or len(poly_cache[key]) == 0:
            continue
        color = layer_colors[key]
        lname = LAYER_NAMES.get(key, f"{key[0]}/{key[1]}")
        print(f"    Rendering {lname} ({len(poly_cache[key])} polys, a={color[3]:.2f})...",
              end=" ", flush=True)
        t0 = time.time()
        render_layer_arrays(canvas, poly_cache[key], bbox, img_size, color)
        print(f"{time.time() - t0:.1f}s")

    canvas = np.clip(canvas, 0, 255).astype(np.uint8)
    canvas = add_glow(canvas, radius=11, strength=0.2)
    canvas = add_vignette(canvas, strength=0.3)
    return canvas


def main():
    parser = argparse.ArgumentParser(description="Render OpenAV1 chip layout")
    parser.add_argument("--preset", default="all",
                        choices=["all"] + list(PRESETS.keys()),
                        help="Render preset (default: all)")
    parser.add_argument("--size", type=int, default=4096,
                        help="Image size in pixels (default: 4096)")
    parser.add_argument("--gds", default=GDS_PATH,
                        help="Path to GDS file")
    parser.add_argument("--output-dir", default="docs",
                        help="Output directory (default: docs)")
    args = parser.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)

    presets_to_render = list(PRESETS.keys()) if args.preset == "all" else [args.preset]

    # Collect all unique layers needed across all presets
    all_layers = set()
    for p in presets_to_render:
        layer_colors, _ = PRESETS[p]()
        all_layers.update(layer_colors.keys())

    # Load GDS once and cache all needed layers
    bbox, poly_cache = load_and_cache_polygons(args.gds, all_layers)

    for preset_name in presets_to_render:
        print(f"\n{'='*60}")
        print(f"  RENDERING: {preset_name}")
        print(f"{'='*60}")

        t0 = time.time()
        img = render_from_cache(bbox, poly_cache, preset_name, args.size)
        total_time = time.time() - t0

        # Save full resolution
        outpath = os.path.join(args.output_dir, f"openav1_{preset_name}_{args.size}.png")
        cv2.imwrite(outpath, img)
        print(f"\n  Saved: {outpath} ({args.size}x{args.size})")

        # Save downscaled versions
        for target_size in [2048, 1200]:
            if target_size < args.size:
                small = cv2.resize(img, (target_size, target_size),
                                   interpolation=cv2.INTER_AREA)
                outpath_small = os.path.join(args.output_dir,
                                             f"openav1_{preset_name}_{target_size}.png")
                cv2.imwrite(outpath_small, small)
                print(f"  Saved: {outpath_small} ({target_size}x{target_size})")

        print(f"  Total render time: {total_time:.1f}s")

    # Create the "hero" image — pick the best preset as the default
    hero_preset = "cyber"
    hero_src = os.path.join(args.output_dir, f"openav1_{hero_preset}_2048.png")
    hero_dst = os.path.join(args.output_dir, "openav1_layout.png")
    if os.path.exists(hero_src):
        import shutil
        shutil.copy2(hero_src, hero_dst)
        print(f"\n  Hero image: {hero_dst} (from {hero_preset})")

    print("\nDone! Review the images in docs/ and pick your favorite.")


if __name__ == "__main__":
    main()
