"""Plan roads and plots from a terrain grid using only the Python standard library.

Run: python gdmc_stage2.py --demo --output layout.json
Or:  python gdmc_stage2.py terrain.json --output layout.json

Input JSON contains heightmap[z][x], biome_map[z][x], and optionally
water_mask[z][x]. Supply the mask for accurate shorelines because a river
biome can include dry land. Coordinates in the output are [x, z], relative
to the input grid. Plot polygons use exclusive right and bottom edges.
"""

import argparse
import heapq
import json
from collections import deque
from pathlib import Path


DIRECTIONS = ((1, 0), (-1, 0), (0, 1), (0, -1))
WATER_BIOMES = {
    "river", "frozen_river", "ocean", "deep_ocean", "warm_ocean",
    "lukewarm_ocean", "cold_ocean", "frozen_ocean", "deep_cold_ocean",
    "deep_frozen_ocean", "deep_lukewarm_ocean",
}


def distance(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def area(x, z, width, depth):
    return {(i, j) for i in range(x, x + width) for j in range(z, z + depth)}


def plan_layout(heightmap, biome_map, water_mask=None):
    """Return road segments, buildable plots, and selected road destinations."""
    if not heightmap or not heightmap[0]:
        raise ValueError("The heightmap must be a nonempty grid.")
    rows, cols = len(heightmap), len(heightmap[0])
    for grid in (heightmap, biome_map, water_mask):
        if grid is not None and (len(grid) != rows or any(len(row) != cols for row in grid)):
            raise ValueError("All terrain grids must have the same rectangular shape.")
    def height(point):
        x, z = point
        return heightmap[z][x]

    def biome(point):
        x, z = point
        return biome_map[z][x].split(":")[-1]

    land = {(x, z) for z in range(rows) for x in range(cols)}

    def is_water(point):
        x, z = point
        if water_mask is not None:
            return water_mask[z][x]
        return biome(point) in WATER_BIOMES

    water = {point for point in land if is_water(point)}
    land -= water

    def neighbors(point):
        x, z = point
        return [(x + dx, z + dz) for dx, dz in DIRECTIONS]

    shore = {point for point in land if water.intersection(neighbors(point))}

    def footprint(point, width):
        radius = width // 2
        x, z = point
        return area(x - radius, z - radius, width, width)

    def usable_centers(width):
        centers = set()
        for point in land:
            cells = footprint(point, width)
            if cells <= land and all(abs(height(c) - height(point)) <= 1 for c in cells):
                centers.add(point)
        return centers

    def route(start, goal, allowed):
        if start not in allowed or goal not in allowed:
            return []
        queue = [(distance(start, goal), 0, start)]
        costs = {start: 0}
        previous = {}
        while queue:
            _, cost, point = heapq.heappop(queue)
            if cost != costs[point]:
                continue
            if point == goal:
                path = [goal]
                while path[-1] != start:
                    path.append(previous[path[-1]])
                return path[::-1]
            for other in neighbors(point):
                if other not in allowed:
                    continue
                rise = abs(height(other) - height(point))
                if rise > 1:
                    continue
                new_cost = cost + 1 + 4 * rise
                if new_cost < costs.get(other, float("inf")):
                    costs[other] = new_cost
                    previous[other] = point
                    heapq.heappush(queue, (new_cost + distance(other, goal), new_cost, other))
        return []

    roads, plots = [], []
    occupied_roads, occupied_plots = set(), set()
    destinations = {}
    result = {"roads": roads, "plots": plots, "destinations": destinations}

    def add_road(kind, path, width):
        roads.append({"type": kind, "width": width, "centerline": path})
        for point in path:
            occupied_roads.update(footprint(point, width))

    # Find the largest connected road corridor that can be reached from a map edge.
    road_width = 3
    allowed = usable_centers(road_width)
    edge = {p for p in allowed if min(p[0], p[1], cols - 1 - p[0], rows - 1 - p[1]) == 1}
    remaining = set(allowed)
    district = set()
    for start in sorted(edge):
        if start not in remaining:
            continue
        queue = deque([start])
        component = {start}
        remaining.remove(start)
        while queue:
            point = queue.popleft()
            for other in neighbors(point):
                if other in remaining and abs(height(other) - height(point)) <= 1:
                    queue.append(other)
                    component.add(other)
                    remaining.remove(other)
        if len(component) > len(district):
            district = component

    if not district:
        return result

    # Measure river proximity once so scoring remains inexpensive on large maps.
    shore_distance = {p: 0 for p in shore}
    queue = deque(shore)
    while queue:
        point = queue.popleft()
        for other in neighbors(point):
            if other in land and other not in shore_distance:
                shore_distance[other] = shore_distance[point] + 1
                queue.append(other)

    # Generate four oriented rectangles from a road cell and a facing direction.
    def plot_candidate(road_cell, direction, frontage, depth, reserved=()):
        dx, dz = direction
        entrance = (road_cell[0] + dx, road_cell[1] + dz)
        cells = {
            (entrance[0] + dx * d - dz * side, entrance[1] + dz * d + dx * side)
            for d in range(depth)
            for side in range(-(frontage // 2), frontage - frontage // 2)
        }
        if (not cells <= land or not cells.isdisjoint(occupied_plots)
                or not cells.isdisjoint(occupied_roads) or not cells.isdisjoint(reserved)):
            return None
        heights = [height(cell) for cell in cells]
        if max(heights) - min(heights) > 2 or abs(height(entrance) - height(road_cell)) > 1:
            return None
        return cells, entrance

    def add_plot(kind, candidate, road_cell):
        cells, entrance = candidate
        left = min(x for x, z in cells)
        right = max(x for x, z in cells) + 1
        top = min(z for x, z in cells)
        bottom = max(z for x, z in cells) + 1
        plots.append({
            "id": len(plots) + 1,
            "type": kind,
            "polygon": [(left, top), (right, top), (right, bottom), (left, bottom)],
            "entrance": entrance,
            "road_access": road_cell,
            "entrance_height": height(entrance),
        })
        occupied_plots.update(cells)

    def center_score(point):
        center = (cols // 2, rows // 2)
        return (distance(point, center) + abs(shore_distance.get(point, 8) - 8), point)

    market_site = None
    for center in sorted(district, key=center_score):
        if center in edge:
            continue
        entrance = min(edge & district, key=lambda p: (distance(p, center), p))
        main = route(entrance, center, district)
        main_cells = set().union(*(footprint(p, road_width) for p in main))
        for dx, dz in DIRECTIONS:
            access = (center[0] + dx, center[1] + dz)
            candidate = plot_candidate(access, (dx, dz), 7, 7)
            if candidate and not candidate[0].intersection(main_cells):
                market_site = candidate, access
                break
        if market_site:
            break

    if not market_site:
        return result
    add_road("main_street", main, road_width)
    add_plot("market", market_site[0], market_site[1])
    entrance = min(p for p in neighbors(entrance)
                   if p in occupied_roads and (p[0] in (0, cols - 1) or p[1] in (0, rows - 1)))
    destinations.update(town_entrance=entrance, market=market_site[0][1])

    # A narrow path can approach dry shoreline cells without crossing water.
    footpath_land = land - occupied_plots
    for bank in sorted(shore & footpath_land, key=lambda p: (distance(p, center), p))[:20]:
        path = route(center, bank, footpath_land)
        if path:
            add_road("waterfront_path", path, 1)
            destinations["dock_approach"] = bank
            break

    # Keep branches that provide access to at least two new building plots.
    side_width = 3
    side_footprints = {p: footprint(p, side_width) for p in allowed}
    for junction in main[4:-4:9]:
        jx, jz = junction
        best_branch = None
        for dx, dz in DIRECTIONS:
            for length in (12, 8):
                target = (jx + length * dx, jz + length * dz)
                available = {
                    (x, z)
                    for x in range(jx - length - 3, jx + length + 4)
                    for z in range(jz - length - 3, jz + length + 4)
                    if (x, z) in side_footprints
                    and side_footprints[x, z].isdisjoint(occupied_plots)
                    and ((x, z) not in occupied_roads or distance((x, z), junction) <= 1)
                }
                path = route(junction, target, available)
                if not path or len(path) > length + 5:
                    continue
                road_cells = set().union(*(side_footprints[p] for p in path))
                reserved = set(road_cells)
                branch_plots = []
                # Every access cell is adjacent to a walkable centerline cell.
                for point in path[2:]:
                    for access in neighbors(point):
                        if access in occupied_roads or access not in road_cells:
                            continue
                        for direction in DIRECTIONS:
                            candidate = plot_candidate(access, direction, 5, 6, reserved)
                            if candidate:
                                reserved.update(candidate[0])
                                branch_plots.append((candidate, access))
                if len(branch_plots) < 2:
                    continue
                score = len(branch_plots), -len(path)
                if best_branch is None or score > best_branch[0]:
                    best_branch = score, path, branch_plots
        if best_branch:
            _, path, branch_plots = best_branch
            add_road("side_street", path, side_width)
            for candidate, access in branch_plots:
                add_plot("house", candidate, access)

    reachable = {entrance}
    queue = deque([entrance])
    while queue:
        point = queue.popleft()
        for other in neighbors(point):
            if (other in occupied_roads and other not in reachable
                    and abs(height(point) - height(other)) <= 1):
                reachable.add(other)
                queue.append(other)

    roadside = sorted(reachable, key=lambda p: (distance(p, entrance), p))
    for road_cell in roadside:
        if distance(road_cell, center) < 9:
            continue
        for direction in DIRECTIONS:
            candidate = plot_candidate(road_cell, direction, 9, 10)
            if candidate:
                add_plot("farm", candidate, road_cell)
                destinations["farm"] = candidate[1]
                break
        if "farm" in destinations:
            break

    for road_cell in sorted(reachable, key=lambda p: (distance(p, center), p)):
        for direction in DIRECTIONS:
            kind = "shop" if distance(road_cell, center) <= 6 else "house"
            candidate = plot_candidate(road_cell, direction, 5, 6)
            if candidate:
                add_plot(kind, candidate, road_cell)

    return result


def demo_terrain():
    width, depth = 64, 44
    water = [[width - 10 + (z // 8) % 2 <= x for x in range(width)] for z in range(depth)]
    heights = [[60 if water[z][x] else 64 + (z < 5) for x in range(width)]
               for z in range(depth)]
    biomes = [["river" if cell else "plains" for cell in row] for row in water]
    return {"heightmap": heights, "biome_map": biomes, "water_mask": water}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("terrain", nargs="?", type=Path)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.demo == (args.terrain is not None):
        parser.error("Choose either a terrain JSON file or --demo.")
    terrain = demo_terrain() if args.demo else json.loads(args.terrain.read_text())
    layout = plan_layout(terrain["heightmap"], terrain["biome_map"], terrain.get("water_mask"))
    args.output.write_text(json.dumps(layout, indent=2) + "\n")
    print(f"Generated {len(layout['roads'])} roads and {len(layout['plots'])} plots.")


if __name__ == "__main__":
    main()
