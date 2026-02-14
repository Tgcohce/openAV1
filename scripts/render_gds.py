#!/usr/bin/env python3
"""render_gds.py — Render OpenAV1 GDS-II layout to PNG.

Uses density heatmap approach: for each polygon, stamp its bounding box
into a per-layer density buffer. Fast O(n) per polygon, no scanline needed.
Produces the classic colorful chip layout image.
"""

import sys
import os
import numpy as np
import gdstk
from PIL import Image

# Metal layers to render: (layer, datatype) → (R, G, B)
RENDER_LAYERS = [
    ((68, 20), (60, 60, 255)),     # met1 — blue
    ((69, 20), (255, 40, 40)),     # met2 — red
    ((70, 20), (40, 255, 40)),     # met3 — green
    ((71, 20), (255, 255, 40)),    # met4 — yellow
    ((72, 20), (255, 140, 30)),    # met5 — orange
]


def render_gds(gds_path, output_path, width=2048, bg=(10, 10, 20)):
    """Render GDS to PNG using bounding-box density stamping."""
    print(f"Loading: {gds_path}")
    lib = gdstk.read_gds(gds_path)

    top = lib.top_level()
    if not top:
        top = [lib.cells[0]]
    cell = top[0]
    print(f"Top cell: {cell.name}")

    bb = cell.bounding_box()
    x0, y0 = bb[0]
    x1, y1 = bb[1]
    cw, ch = x1 - x0, y1 - y0
    print(f"Die: {cw:.0f} x {ch:.0f} um")

    img_w = width
    img_h = int(width * ch / cw)
    sx, sy = img_w / cw, img_h / ch
    print(f"Image: {img_w} x {img_h} px")

    # One density buffer per layer
    layers_data = []

    for (layer, dt), color in RENDER_LAYERS:
        print(f"  Layer {layer}/{dt}...", end=" ", flush=True)
        polys = cell.get_polygons(layer=layer, datatype=dt, depth=-1)
        print(f"{len(polys)} polys...", end=" ", flush=True)

        if not polys:
            print("skip")
            continue

        density = np.zeros((img_h, img_w), dtype=np.float32)

        for poly in polys:
            pts = poly.points
            # Bounding box in pixel coordinates
            pxmin = int((pts[:, 0].min() - x0) * sx)
            pxmax = int((pts[:, 0].max() - x0) * sx)
            pymin = int((y1 - pts[:, 1].max()) * sy)  # flip Y
            pymax = int((y1 - pts[:, 1].min()) * sy)

            # Clamp
            pxmin = max(0, min(img_w - 1, pxmin))
            pxmax = max(0, min(img_w - 1, pxmax))
            pymin = max(0, min(img_h - 1, pymin))
            pymax = max(0, min(img_h - 1, pymax))

            if pxmin <= pxmax and pymin <= pymax:
                density[pymin:pymax+1, pxmin:pxmax+1] += 1.0

        # Normalize: log scale for better contrast
        mask = density > 0
        if mask.any():
            density[mask] = np.log1p(density[mask])
            dmax = density.max()
            if dmax > 0:
                density /= dmax

        layers_data.append((density, color))
        print(f"done (max density={density.max():.2f})")

    # Composite: blend layers onto background
    img = np.zeros((img_h, img_w, 3), dtype=np.float32)
    img[:, :, 0] = bg[0] / 255.0
    img[:, :, 1] = bg[1] / 255.0
    img[:, :, 2] = bg[2] / 255.0

    for density, (r, g, b) in layers_data:
        alpha = density * 0.6  # max alpha per layer
        cr, cg, cb = r / 255.0, g / 255.0, b / 255.0
        for c, cv in enumerate([cr, cg, cb]):
            img[:, :, c] = img[:, :, c] * (1 - alpha) + cv * alpha

    # To uint8
    out = (np.clip(img, 0, 1) * 255).astype(np.uint8)
    Image.fromarray(out, "RGB").save(output_path, "PNG", optimize=True)
    fsize = os.path.getsize(output_path)
    print(f"\nSaved: {output_path} ({fsize // 1024} KB)")


if __name__ == "__main__":
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    runs = os.path.join(root, "synth", "runs")
    gds_path = None

    if os.path.isdir(runs):
        rdirs = sorted([d for d in os.listdir(runs) if d.startswith("RUN_")])
        if rdirs:
            for sub in [
                os.path.join("final", "klayout_gds", "openav1_synth_top.klayout.gds"),
                os.path.join("final", "gds", "openav1_synth_top.gds"),
            ]:
                p = os.path.join(runs, rdirs[-1], sub)
                if os.path.isfile(p):
                    gds_path = p
                    break

    if len(sys.argv) > 1:
        gds_path = sys.argv[1]

    if gds_path is None:
        print("No GDS found. Usage: render_gds.py [gds] [out.png]")
        sys.exit(1)

    out = os.path.join(root, "docs", "openav1_layout.png")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if len(sys.argv) > 2:
        out = sys.argv[2]

    render_gds(gds_path, out)
