"""Offline site inspector. The browser renders planner output, never a second plan."""
import base64
import json
from pathlib import Path

from gdmc_road_map import terrain_image


def write_site_map(path, terrain, layout, scores):
    heights = terrain["heightmap"]
    grid = layout["region_map"]
    blocked = terrain.get("blocked_mask")
    levels = [y for row in heights for y in row]
    low, high = min(levels), max(levels)
    layers = {}
    for key, layer in scores.items():
        # 255 is water, 254 is excluded ground. Other values are 0..100.
        data = bytes(255 if not region else 254 if blocked and blocked[z][x]
                     else layer.get((x, z), 0) for z, row in enumerate(grid)
                     for x, region in enumerate(row))
        layers[key] = base64.b64encode(data).decode("ascii")
    data = dict(width=len(grid[0]), depth=len(grid), height=heights,
                base=terrain_image(grid, heights, low, high), layers=layers,
                origin=terrain.get("origin_xz"), plots=layout["plots"], roads=layout["roads"],
                plan=layout["postwar"])
    template = Path(__file__).with_name("gdmc_site_map.html.in").read_text(encoding="utf-8")
    payload = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    path.write_text(template.replace("__POSTWAR_PLAN__", payload), encoding="utf-8")
