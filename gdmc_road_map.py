"""Export a standalone, whole-map view of the built roads and their surface elevations."""
import base64
from heapq import nlargest
from itertools import combinations, groupby
import json
from pathlib import Path

from gdmc_maps import png_bytes
from gdmc_regions import centerline_edges
from gdmc_routing import cost_field, survey_edges


def grade_runs(levels):
    """Group edges by the largest local height range within four steps containing that edge."""
    steps = len(levels) - 1
    if steps < 1:
        return []
    span = min(4, steps)
    windows = [levels[i:i + span + 1] for i in range(steps - span + 1)]
    changes = [max(window) - min(window) for window in windows]

    def category(edge):
        # Only compare windows that contain this edge.
        first = max(0, edge - span + 1)
        stop = min(edge + 1, len(changes))
        return min(2, max(changes[first:stop]))

    runs = []
    start = 0
    for grade, group in groupby(map(category, range(steps))):
        end = start + sum(1 for _ in group)
        runs.append([start, end, grade])
        start = end
    return runs


def terrain_image(grid, heights, low, high):
    """Shade dry ground by elevation. Keep regional boundaries distinct from height contours."""
    palette = [(201, 216, 180), (152, 184, 147), (178, 176, 140), (215, 198, 165), (235, 229, 209)]
    pixels = []
    for z, row in enumerate(grid):
        colors = []
        for x, region in enumerate(row):
            if not region:
                colors.append((168, 201, 211))
                continue
            level = heights[z][x]
            t = (level - low) * (len(palette) - 1) / max(1, high - low)
            i = min(len(palette) - 2, int(t))
            color = [round(a + (b - a) * (t - i)) for a, b in zip(palette[i], palette[i+1])]
            west = heights[z][x-1] if x and row[x-1] else level
            north = heights[z-1][x] if z and grid[z-1][x] else level
            shade = max(-24, min(18, 4 * (west - level) + 5 * (north - level)))
            if level // 4 != west // 4 or level // 4 != north // 4:
                shade -= 12
            border = (x and row[x-1] not in (0, region)) or (z and grid[z-1][x] not in (0, region))
            if border:
                color = [(channel + 245) // 2 for channel in color]
            colors.append(tuple(max(0, min(255, channel + shade)) for channel in color))
        pixels.append(colors)
    return "data:image/png;base64," + base64.b64encode(png_bytes(pixels)).decode("ascii")


def road_map_data(terrain, layout):
    heights, grid = terrain["heightmap"], layout["region_map"]
    width, depth = len(heights[0]), len(heights)
    land = {(x, z) for z, row in enumerate(grid) for x, number in enumerate(row) if number}

    def height(p):
        return heights[p[1]][p[0]]

    limits = [min(map(height, land)), max(map(height, land))] if land else []
    built = layout["roads"]
    decks = [road for road in built if road["type"] == "bridge"]
    deck_y = {tuple(p): road["deck_y"] for road in decks for p in road["centerline"]}
    points = sorted({tuple(p) for road in built for p in road["centerline"]})
    index = {p: i for i, p in enumerate(points)}
    nodes = [(x, z, deck_y.get((x, z), heights[z][x])) for x, z in points]
    roads = []
    for road in built:
        line = [index[tuple(p)] for p in road["centerline"]]
        roads.append({"kind": road["type"], "width": road["width"], "line": line,
                      "grades": grade_runs([nodes[i][2] for i in line])})

    # A vehicle changes streets at a shared centerline cell. Footpaths can be inspected separately.
    driven = centerline_edges(road for road in built if road["width"] > 1)
    bridges = centerline_edges(decks)
    travel, _ = survey_edges(land, height) if driven else ({}, {})
    costs = {edge: 1 if edge in bridges else travel[edge] for edge in driven}
    edges = [[index[a], index[b], cost] for (a, b), cost in sorted(costs.items())]
    vehicle_points = {p for edge in driven for p in edge}
    hubs = []
    groups = {}
    for region in layout["regions"]:
        p = region["junction"]
        if not region["junction_reachable"] or p is None or tuple(p) not in vehicle_points:
            continue
        p = tuple(p)
        if p not in groups:
            visited, _, _ = cost_field([p], vehicle_points, costs)
            groups.update(dict.fromkeys(visited, region["id"]))
        hubs.append({"region": region["id"], "name": region["name"], "node": index[p], "group": groups[p]})

    # Start with a pair far apart on the same connected road network.
    pairs = ((a, b) for a, b in combinations(hubs, 2) if a["group"] == b["group"])

    def separation(pair):
        (x, z), (xx, zz) = (points[h["node"]] for h in pair)
        return (xx - x)**2 + (zz - z)**2

    candidates = nlargest(12, pairs, key=separation)
    previews = [[h["node"] for h in sorted(pair, key=lambda h: points[h["node"]])] for pair in candidates]
    return {"width": width, "depth": depth, "seed": layout.get("terrain_seed", terrain.get("terrain_seed")),
            "island": layout["landscape"]["surrounded_by_sea"], "regionCount": len(layout["regions"]),
            "heightRange": limits, "terrainImage": terrain_image(grid, heights, *(limits or [0, 0])),
            "nodes": nodes, "roads": roads, "edges": edges, "hubs": hubs,
            "previewPairs": previews}


def write_road_map(path, terrain, layout):
    data = json.dumps(road_map_data(terrain, layout), separators=(",", ":")).replace("<", "\\u003c")
    template = Path(__file__).with_name("gdmc_road_map.html.in").read_text(encoding="utf-8")
    path.write_text(template.replace("__ROAD_MAP_DATA__", data), encoding="utf-8")
