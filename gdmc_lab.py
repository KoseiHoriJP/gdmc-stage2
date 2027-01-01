"""Preview GDMC Stage 2 on a local Minecraft Java test world, then optionally pave its roads.

Put this file beside gdmc_stage2.py. Run it with Python 3 while a fresh singleplayer
Overworld is open in GDMC HTTP 1.8.4. In Minecraft chat, set the test area first:
    /buildarea set ~-32 -64 ~-32 ~31 319 ~31
"""

import argparse
import json
import sys
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from urllib.parse import urlencode

try:
    from gdmc_maps import png_bytes
    from gdmc_stage2 import footprint, plan_layout, street_pixels
except ImportError as error:
    sys.exit(f"Place gdmc_lab.py next to gdmc_stage2.py in the fully extracted project.\n{error}")


AREA_COMMAND = "/buildarea set ~-32 -64 ~-32 ~31 319 ~31"
OUTPUT = Path(__file__).resolve().parent
GROUND = {
    "minecraft:grass_block", "minecraft:dirt", "minecraft:coarse_dirt", "minecraft:rooted_dirt",
    "minecraft:podzol", "minecraft:gravel", "minecraft:sand", "minecraft:red_sand",
    "minecraft:stone", "minecraft:andesite", "minecraft:diorite", "minecraft:granite",
    "minecraft:clay", "minecraft:mud",
}
HEADROOM = {
    "minecraft:air", "minecraft:cave_air", "minecraft:short_grass", "minecraft:tall_grass",
    "minecraft:fern", "minecraft:large_fern",
}
WET = {
    "minecraft:water", "minecraft:lava", "minecraft:bubble_column", "minecraft:seagrass",
    "minecraft:tall_seagrass", "minecraft:kelp", "minecraft:kelp_plant",
}
# Priority at intersections, material, preview colour.
STYLES = {
    "main_street": (3, "stone_bricks", (255, 248, 218)),
    "collector_street": (2, "polished_andesite", (235, 145, 68)),
    "mountain_road": (2, "polished_andesite", (235, 145, 68)),
    "side_street": (1, "cobblestone", (245, 213, 161)),
    "local_link": (1, "cobblestone", (245, 213, 161)),
    "footpath": (0, "packed_mud", (255, 201, 0)),
    "mountain_trail": (0, "packed_mud", (255, 201, 0)),
    "waterfront_path": (0, "packed_mud", (255, 201, 0)),
}


def request(endpoint, *, placements=None, **params):
    """Use only the local GDMC HTTP interface. Never retry a write automatically."""
    method = "GET" if placements is None else "PUT"
    body = None if placements is None else json.dumps(placements).encode("utf-8")
    path = endpoint + ("?" + urlencode(params) if params else "")
    connection = HTTPConnection("127.0.0.1", 9000, timeout=60)
    try:
        connection.request(method, path, body, {"Content-Type": "application/json"})
        response = connection.getresponse()
        raw = response.read()
    except (OSError, HTTPException) as error:
        raise RuntimeError(
            "Could not reach GDMC on this PC at localhost:9000. Open your modded Java "
            "world, leave it unpaused and try again."
        ) from error
    finally:
        connection.close()
    if response.status == 404 and endpoint == "/buildarea":
        raise RuntimeError(f"Set the area in Minecraft chat first: {AREA_COMMAND}")
    if response.status != 200:
        raise RuntimeError(f"GDMC {endpoint} returned {response.status}: {raw[:240].decode(errors='replace')}")
    try:
        return json.loads(raw)
    except ValueError as error:
        raise RuntimeError(f"Unexpected response from {endpoint}. Check the GDMC HTTP mod.") from error


@dataclass(frozen=True)
class Area:
    x: int
    z: int
    width: int
    depth: int
    bottom: int
    top: int


def build_area():
    box = request("/buildarea")
    if not isinstance(box, dict) or not all(
        type(box.get(k)) is int for k in ("xFrom", "yFrom", "zFrom", "xTo", "yTo", "zTo")
    ):
        raise RuntimeError(f"Set your build area first: {AREA_COMMAND}")
    width = box["xTo"] - box["xFrom"] + 1
    depth = box["zTo"] - box["zFrom"] + 1
    if not (1 <= width <= 256 and 1 <= depth <= 256):
        raise RuntimeError(f"This lab preview covers up to 256 x 256. Try {AREA_COMMAND}")
    return Area(box["xFrom"], box["zFrom"], width, depth, box["yFrom"], box["yTo"])


def read_heights(area):
    columns = request("/heightmap", type="MOTION_BLOCKING_NO_PLANTS",
                      x=area.x, z=area.z, dx=area.width, dz=area.depth)
    if len(columns) != area.width or any(len(column) != area.depth for column in columns):
        raise RuntimeError("Heightmap size differs from the selected area. Check the mod version.")
    # The HTTP map indexes [x][z] and gives first free Y. Stage 2 uses [z][x] and ground Y.
    heights = [[columns[x][z] - 1 for x in range(area.width)] for z in range(area.depth)]
    if any(y < area.bottom or y + 2 > area.top for row in heights for y in row):
        raise RuntimeError(f"Include the ground and two blocks above it in the build area. Try {AREA_COMMAND}")
    return heights


def surface_samples(area, heights, endpoint, layers):
    """Query small boxes that follow the surface, including both headroom blocks when paving."""
    samples = {}
    for left in range(0, area.width, 16):
        for north in range(0, area.depth, 16):
            xs = range(left, min(left + 16, area.width))
            zs = range(north, min(north + 16, area.depth))
            levels = [heights[z][x] for z in zs for x in xs]
            low = min(levels)
            rows = request(endpoint, x=area.x + left, y=low, z=area.z + north,
                           dx=len(xs), dy=max(levels) - low + layers, dz=len(zs),
                           withinBuildArea="true")
            ids = {(r["x"] - area.x, r["y"], r["z"] - area.z): r["id"] for r in rows}
            for z in zs:
                for x in xs:
                    y = heights[z][x]
                    try:
                        samples[x, z] = tuple(ids[x, y + step, z] for step in range(layers))
                    except KeyError as error:
                        raise RuntimeError(f"Incomplete {endpoint} response. Check the selected area.") from error
    return samples


def survey(area):
    heights = read_heights(area)
    columns = surface_samples(area, heights, "/blocks", 3)
    biomes = surface_samples(area, heights, "/biomes", 1)
    terrain = {"origin_xz": [area.x, area.z], "heightmap": heights, "biome_map": [], "water_mask": []}
    for z in range(area.depth):
        terrain["biome_map"].append([biomes[x, z][0] for x in range(area.width)])
        terrain["water_mask"].append([
            columns[x, z][0] in WET for x in range(area.width)
        ])
    return terrain, columns


def preview(area, terrain, columns, *, postwar=False, prepare=False):
    inspector = None
    if prepare:
        if not postwar:
            raise ValueError("Use site preparation with postwar mode.")
        from gdmc_prepare_lab import Inspector
        inspector = Inspector(area, terrain, columns, request, GROUND, HEADROOM)
    scores = {} if postwar else None
    if postwar:
        # Unknown surfaces, structures, lava and blocked headroom must be excluded
        # before routing. Keep real water for the shoreline survey.
        def blocked(x, z):
            ground, feet, head = columns[x, z]
            if ground in WET:
                return ground == "minecraft:lava"
            if inspector:
                return ground not in GROUND or not inspector.clearable(x, z)
            return ground not in GROUND or feet not in HEADROOM or head not in HEADROOM

        terrain["blocked_mask"] = [[blocked(x, z) for x in range(area.width)]
                                   for z in range(area.depth)]
        (OUTPUT / "lab_terrain.json").write_text(json.dumps(terrain), encoding="utf-8")
    layout = plan_layout(terrain["heightmap"], terrain["biome_map"], terrain["water_mask"],
                         postwar=postwar, blocked_mask=terrain.get("blocked_mask") if postwar else None,
                         score_maps=scores, prepare=prepare,
                         tree_mask=terrain.get("tree_mask") if prepare else None)
    layout["origin_xz"] = terrain["origin_xz"]
    if postwar:
        from gdmc_site_map import write_site_map
        write_site_map(OUTPUT / "lab_sites.html", terrain, layout, scores)
        print(f"Open {OUTPUT / 'lab_sites.html'} for sites, the road and suitability layers.")
        theme = layout["postwar"]
        if theme["status"] != "planned":
            print(theme["reason"])
        else:
            print(f"Guarded road: {theme['grain_road_steps']} steps. Both local networks verified.")
    # Preview actual road materials. Site work is shown in the interactive map.
    pixels = street_pixels(terrain, dict(layout, plots=[], roads=[]))
    styles = {}
    for road in layout["roads"]:
        style = STYLES[road["type"]]
        for point in road["centerline"]:
            for cell in footprint(point, road["width"]):
                if cell not in styles or style[0] > styles[cell][0]:
                    styles[cell] = style

    work = {}
    skipped = []
    for (x, z), (_, material, color) in sorted(styles.items()):
        ground, feet, head = columns[x, z]
        target = "minecraft:" + material
        if ground == target:
            pixels[z][x] = color
        elif ground in GROUND and (inspector.clearable(x, z) if inspector else
                                    feet in HEADROOM and head in HEADROOM):
            pixels[z][x] = color
            work[x, z] = {"x": area.x + x, "y": terrain["heightmap"][z][x],
                          "z": area.z + z, "id": target}
        else:
            skipped.append([x, z])
            pixels[z][x] = (209, 31, 70)
    layout["skipped_road_cells"] = skipped
    prepared = None
    if inspector and not skipped:
        prepared = inspector.plan(layout, work)
        info = layout["site_work"]
        print(f"Site work: {len(info['trees'])} trees, {info['cut_blocks']} cuts, "
              f"{info['fill_blocks']} fills. {len(prepared.changes)} total block changes including roads.")
        print("Review Site work in lab_sites.html and the exact edits in lab_layout.json.")
    (OUTPUT / "lab_layout.json").write_text(json.dumps(layout, indent=2), encoding="utf-8")
    scale = max(1, min(16, 1024 // max(area.width, area.depth)))
    (OUTPUT / "lab_preview.png").write_bytes(png_bytes(pixels, scale))
    print(f"{len(layout['regions'])} terrain areas, {len(layout['roads'])} road/path segments.")
    print(f"Open {OUTPUT / 'lab_preview.png'}")
    print(f"{len(work)} road blocks to replace. Red marks {len(skipped)} skipped positions.")
    if postwar and skipped:
        raise RuntimeError("The protected road would have gaps. No blocks placed.")
    return prepared if prepared is not None else work


def build(area, terrain, columns, work):
    if build_area() != area or read_heights(area) != terrain["heightmap"]:
        raise RuntimeError("The area or terrain changed. Run again for a new preview.")
    if not isinstance(work, dict):
        from gdmc_prepare_lab import place
        return place(area, work, request, build_area)
    current = surface_samples(area, terrain["heightmap"], "/blocks", 3)
    if any(current[cell] != columns[cell] for cell in work):
        raise RuntimeError("The ground or headroom changed. Run again for a new preview.")

    blocks = list(work.values())
    for start in range(0, len(blocks), 512):
        if build_area() != area:
            raise RuntimeError("The build area changed during placement.")
        batch = blocks[start:start + 512]
        result = request("/blocks", placements=batch, withinBuildArea="true", spawnDrops="false")
        if len(result) != len(batch) or any(r.get("status") != 1 for r in result):
            raise RuntimeError("Minecraft did not confirm every placement.")
    actual = surface_samples(area, terrain["heightmap"], "/blocks", 1)
    missing = sum(actual[cell][0] != block["id"] for cell, block in work.items())
    if missing:
        raise RuntimeError(f"{missing} road blocks failed the in-world check.")
    print(f"Verified {len(work)} newly paved blocks. Fly up to see the network.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postwar", action="store_true",
                        help="Select a large area with a river or lake, a dry bank and a reachable plateau.")
    parser.add_argument("--prepare", action="store_true",
                        help="Preview clearing trees, leveling building sites and paving with --postwar.")
    args = parser.parse_args()
    if args.prepare and not args.postwar:
        parser.error("Use --prepare together with --postwar.")
    print("Looking for a Minecraft Java test world on this PC...")
    area = build_area()
    print(f"Reading {area.width} x {area.depth} blocks from X={area.x}, Z={area.z} in the Overworld.")
    terrain, columns = survey(area)
    work = preview(area, terrain, columns, postwar=args.postwar, prepare=args.prepare)
    if not work:
        print("No road blocks to place." if args.postwar else
              "Nothing to pave here. Try an open plain with some gentle slopes.")
        return
    action = "clear marked trees, grade sites and pave" if args.prepare else "pave"
    answer = input(f"Disposable test worlds only. Type BUILD to {action}, or press Enter for preview only. ")
    if answer.strip() != "BUILD":
        print("Preview only. No blocks placed.")
        return
    try:
        build(area, terrain, columns, work)
    except (RuntimeError, KeyboardInterrupt) as error:
        raise RuntimeError(f"{error} Build stopped. Check for partial terrain and road edits before retrying.") from error


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"GDMC lab: {error}")
    except (EOFError, KeyboardInterrupt):
        sys.exit("Stopped.")
