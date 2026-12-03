"""Plan roads and plots from a terrain grid using only the Python standard library.

Run: python gdmc_stage2.py --demo --output layout.json
Run the flat-city example with --demo flat.
Or:  python gdmc_stage2.py terrain.json --output layout.json
Use --bridge to allow one crossing where both banks support a road.
Use --coverage 90 to request wider coverage and --preview town.png to see the plan.

Input JSON contains heightmap[z][x], biome_map[z][x], and optionally
water_mask[z][x]. Supply the mask for accurate shorelines because a river
biome can include dry land. Coordinates in the output are [x, z], relative
to the input grid. Plot polygons use exclusive right and bottom edges.
"""

import argparse
import gzip
import heapq
import json
import struct
import zlib
from collections import deque
from itertools import combinations, groupby
from pathlib import Path


DIRECTIONS = ((1, 0), (-1, 0), (0, 1), (0, -1))
ROAD_WIDTH = 3
MAIN_ROAD_WIDTH = 5
BLOCK_WIDTH, BLOCK_DEPTH = 18, 16
MAX_BRIDGE_SPAN = 14
WOODED_BIOMES = ("forest", "taiga", "jungle", "grove")
SERVICE_RADIUS = 12
DEFAULT_COVERAGE = 85
WATER_BIOMES = {
    "river", "frozen_river", "ocean", "deep_ocean", "warm_ocean",
    "lukewarm_ocean", "cold_ocean", "frozen_ocean", "deep_cold_ocean",
    "deep_frozen_ocean", "deep_lukewarm_ocean",
}


def distance(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def area(x, z, width, depth):
    return {(i, j) for i in range(x, x + width) for j in range(z, z + depth)}


def neighbors(point):
    x, z = point
    return ((x + dx, z + dz) for dx, dz in DIRECTIONS)


def footprint(point, width):
    x, z = point
    radius = width // 2
    return area(x - radius, z - radius, width, width)


def straight_line(a, b):
    """Return the cells of an axis-aligned line, including both ends."""
    if a[0] != b[0] and a[1] != b[1]:
        raise ValueError("Street grids need axis-aligned edges.")
    x, z = a
    dx = (b[0] > x) - (b[0] < x)
    dz = (b[1] > z) - (b[1] < z)
    return [(x + i * dx, z + i * dz) for i in range(distance(a, b) + 1)]


def walk_distances(start, allowed, height, limit=None):
    """Count walkable steps through a set of cells, optionally up to a limit."""
    steps = {start: 0}
    queue = deque([start])
    while queue:
        point = queue.popleft()
        if steps[point] == limit:
            continue
        for other in neighbors(point):
            if (other in allowed and other not in steps
                    and abs(height(other) - height(point)) <= 1):
                steps[other] = steps[point] + 1
                queue.append(other)
    return steps


def extend_service(distances, streets, corridor, height):
    """Update walking distances within SERVICE_RADIUS of vehicle street centerlines."""
    queue = deque()
    for point in streets:
        if point in corridor and distances.get(point) != 0:
            distances[point] = 0
            queue.append(point)
    while queue:
        point = queue.popleft()
        steps = distances[point] + 1
        if steps > SERVICE_RADIUS:
            continue
        for other in neighbors(point):
            if (other in corridor and steps < distances.get(other, SERVICE_RADIUS + 1)
                    and abs(height(other) - height(point)) <= 1):
                distances[other] = steps
                queue.append(other)


def nearest_streets(streets, corridor, height):
    """Find the nearest connected street on the same side of terrain barriers."""
    nearest = {p: p for p in sorted(streets) if p in corridor}
    queue = deque(nearest)
    while queue:
        point = queue.popleft()
        for other in neighbors(point):
            if (other in corridor and other not in nearest
                    and abs(height(other) - height(point)) <= 1):
                nearest[other] = nearest[point]
                queue.append(other)
    return nearest


def route(start, goal, allowed, height, penalties=None):
    """Find a terrain-aware A* route and its cost. An empty path is unreachable."""
    if start not in allowed or goal not in allowed:
        return [], 0

    penalties = penalties or {}
    initial = (start, -1)
    remaining = distance(start, goal)
    queue = [(remaining, remaining, 0, start, -1)]
    costs = {initial: 0}
    previous = {}
    while queue:
        _, _, cost, point, heading = heapq.heappop(queue)
        state = (point, heading)
        if cost != costs[state]:
            continue
        if point == goal:
            path = [goal]
            while state != initial:
                state = previous[state]
                path.append(state[0])
            return path[::-1], cost

        for direction, other in enumerate(neighbors(point)):
            if other not in allowed:
                continue
            rise = abs(height(other) - height(point))
            if rise > 1:
                continue
            turn = int(heading != -1 and direction != heading)
            new_cost = cost + 1 + 6 * rise + turn + penalties.get(other, 0)
            next_state = (other, direction)
            if new_cost < costs.get(next_state, float("inf")):
                costs[next_state] = new_cost
                previous[next_state] = state
                remaining = distance(other, goal)
                heapq.heappush(queue, (new_cost + remaining, remaining, new_cost, other, direction))
    return [], 0


def nearest_shore(land, shore):
    """Measure distance to the bank through dry land for site and path selection."""
    distances = {point: 0 for point in shore}
    queue = deque(shore)
    while queue:
        point = queue.popleft()
        for other in neighbors(point):
            if other in land and other not in distances:
                distances[other] = distances[point] + 1
                queue.append(other)
    return distances


def choose_buildable_areas(corridor, edge, width, depth, shore_distance, height):
    """Pick separated junctions surrounded by broad patches of flat ground."""
    span = max(width, depth)
    target_count = min(6, (span + 95) // 96)
    spacing = max(16, min(64, span // 4))
    map_center = (width // 2, depth // 2)
    interior = corridor - edge
    sample = [p for p in interior if p[0] % 4 == 0 and p[1] % 4 == 0]

    flat_ground = set()
    for point in corridor:
        pad = footprint(point, 5)
        if pad <= corridor:
            heights = [height(p) for p in pad]
            if max(heights) - min(heights) <= 2:
                flat_ground.add(point)

    candidates = []
    for x, z in sample or interior or corridor:
        # Estimate local buildable space within a 21 by 21 block window.
        space = sum(
            (i, j) in flat_ground
            for i in range(x - 10, x + 11)
            for j in range(z - 10, z + 11)
        )
        point = (x, z)
        shore_offset = abs(shore_distance.get(point, 24) - 24)
        candidates.append((-space, shore_offset, distance(point, map_center), point))

    centers = []
    for negative_space, _, _, point in sorted(candidates):
        if centers and negative_space > -150:
            break
        if all(distance(point, center) >= spacing for center in centers):
            centers.append(point)
        if len(centers) == target_count:
            break
    return centers


def align_junctions(centers, corridor, height):
    """Align nearby flat-ground junctions with the first district's street grid."""
    origin_x, origin_z = centers[0]
    for i, (x, z) in enumerate(centers[1:], start=1):
        aligned = (
            origin_x + round((x - origin_x) / BLOCK_WIDTH) * BLOCK_WIDTH,
            origin_z + round((z - origin_z) / BLOCK_DEPTH) * BLOCK_DEPTH,
        )
        pad = footprint(aligned, 5)
        if aligned not in centers and pad <= corridor:
            elevations = [height(point) for point in pad]
            if max(elevations) - min(elevations) <= 2:
                centers[i] = aligned


def through_street(entry, width, depth, corridor, height):
    """Use a straight through street when a shallow corridor reaches opposite edges."""
    x, z = entry
    ends = []
    if x in (1, width - 2):
        ends.append((width - 1 - x, z))
    if z in (1, depth - 2):
        ends.append((x, depth - 1 - z))

    for end in sorted(ends, key=lambda p: -distance(entry, p)):
        path = straight_line(entry, end)
        if len(path) >= 64 and all(p in corridor for p in path):
            levels = [height(point) for point in path]
            if max(levels) - min(levels) <= 2:
                return path
    return []


def connect_buildable_areas(entrance, centers, corridor, height, penalties, backbone):
    """Connect the entrance and junctions using Prim's tree of feasible A* routes."""
    candidates = []
    for a, b in combinations([entrance, *centers], 2):
        path, cost = route(a, b, corridor, height, penalties)
        if path:
            candidates.append((cost, a, b, path))
    candidates.sort()

    centerlines = {entrance, *backbone}
    connected = centerlines.intersection([entrance, *centers])
    while len(connected) < len(centers) + 1:
        link = next((c for c in candidates if (c[1] in connected) != (c[2] in connected)), None)
        if link is None:
            break
        _, a, b, path = link
        # Follow the new junction's route up to its first contact with an existing road.
        if a in connected:
            path = path[::-1]
        connected.add(path[0])
        join = next(i for i, point in enumerate(path) if point in centerlines)
        path = path[:join + 1]
        centerlines.update(path)
        if len(path) > 1:
            yield path


def bridge_options(shore, land, water, corridor, road_cells, height):
    """Find straight, level deck footprints joining separate road corridors."""
    for x, z in sorted(shore):
        for dx, dz in DIRECTIONS:
            start = (x - dx, z - dz)
            if start not in corridor or (x + dx, z + dz) not in water:
                continue

            span = 1
            while (span <= MAX_BRIDGE_SPAN
                   and (x + (span + 1) * dx, z + (span + 1) * dz) in water):
                span += 1
            if span > MAX_BRIDGE_SPAN:
                continue

            end = (x + (span + 2) * dx, z + (span + 2) * dz)
            if end in corridor or end not in road_cells:
                continue
            path = [(x + i * dx, z + i * dz) for i in range(-1, span + 3)]
            deck_y = height(start)
            cells = set().union(*(footprint(point, ROAD_WIDTH) for point in path))
            if all((point in land and height(point) == deck_y)
                   or (point in water and height(point) < deck_y) for point in cells):
                yield path, cells, deck_y, span


def survey_blocks(centers, rows, cols, corridor, land, shore, woodland, height):
    """Find complete street blocks with walkable perimeters and usable lot interiors."""
    # Survey the whole connected area. Streets can grow across district boundaries.
    # Offset alternate cross streets between collectors to form T-junctions.
    origin_x, origin_z = centers[0]
    collector_x = {x for x, _ in centers}

    def cross_street(axis, row):
        if axis in collector_x or (axis - origin_x) // BLOCK_WIDTH % 2 == 0:
            return axis
        return axis + (3 if row % 2 else -3)

    pending = []
    for row, z in enumerate(range(origin_z % BLOCK_DEPTH, rows - BLOCK_DEPTH, BLOCK_DEPTH)):
        for x in range(origin_x % BLOCK_WIDTH - BLOCK_WIDTH, cols, BLOCK_WIDTH):
            left, right = cross_street(x, row), cross_street(x + BLOCK_WIDTH, row)
            bottom = z + BLOCK_DEPTH
            corners = [(left, z), (right, z), (right, bottom), (left, bottom)]
            sides = [straight_line(a, b) for a, b in zip(corners, corners[1:] + corners[:1])]
            perimeter = {p for side in sides for p in side}
            if not perimeter <= corridor:
                continue
            zone = area(left - 1, z - 1, right - left + 3, BLOCK_DEPTH + 3)
            if not zone <= land or not zone.isdisjoint(shore):
                continue
            # Check the grade of each street and whether lots can use the interior.
            # A gentle rise from one end of a neighborhood to the other is fine.
            if max(map(height, zone)) - min(map(height, zone)) > 4:
                continue
            if any(abs(height(a) - height(b)) > 2
                   for side in sides for a, b in zip(side, side[5:])):
                continue
            if any(sum(abs(height(a) - height(b)) for a, b in zip(side, side[1:]))
                   > len(side) // 3 for side in sides):
                continue
            mid_x, mid_z = (left + right) // 2, (z + bottom) // 2
            lot_pads = [area(x0, z0, 5, 6) for x0 in (left + 3, right - 7)
                        for z0 in (z + 2, bottom - 7)]
            if sum(max(map(height, pad)) - min(map(height, pad)) <= 2 for pad in lot_pads) < 2:
                continue
            street_zone = set().union(*(footprint(p, ROAD_WIDTH) for p in perimeter))
            inside = area(left + 3, z + 3, right - left - 5, BLOCK_DEPTH - 5)
            wooded = len(zone & woodland) / len(zone)
            priority = min(distance((mid_x, mid_z), c) for c in centers) + round(10 * wooded)
            pending.append((priority, corners, sides, perimeter, street_zone, inside))
    return sorted(pending, key=lambda block: (block[0], block[1][0]))


def plan_layout(heightmap, biome_map, water_mask=None, *, allow_bridge=False,
                coverage_target=DEFAULT_COVERAGE):
    """Return road segments, buildable plots, and selected road destinations."""
    if not 0 < coverage_target <= 100:
        raise ValueError("Coverage must be greater than zero and at most 100 percent.")
    if not heightmap or not heightmap[0]:
        raise ValueError("The heightmap must be a nonempty grid.")
    rows, cols = len(heightmap), len(heightmap[0])
    for grid in (heightmap, biome_map, water_mask):
        if grid is not None and (len(grid) != rows or any(len(row) != cols for row in grid)):
            raise ValueError("All terrain grids must have the same rectangular shape.")

    def height(point):
        x, z = point
        return heightmap[z][x]

    def is_water(x, z):
        if water_mask is not None:
            return water_mask[z][x]
        return biome_map[z][x].split(":")[-1] in WATER_BIOMES

    land = set()
    water = set()
    for z in range(rows):
        for x in range(cols):
            (water if is_water(x, z) else land).add((x, z))

    roads, plots, city_blocks = [], [], []
    occupied_roads, occupied_plots = set(), set()
    bridge_deck = {}
    destinations = {}
    result = {"roads": roads, "plots": plots, "destinations": destinations, "city_blocks": city_blocks}

    coverage = {
        "target_percent": coverage_target, "walking_radius": SERVICE_RADIUS,
        "map_road_suitable_cells": 0, "connected_suitable_cells": 0,
        "served_cells": 0, "served_percent": 0.0,
    }
    result["coverage"] = coverage

    def road_height(point):
        return bridge_deck.get(point, height(point))

    # A road needs a dry, walkable footprint around every centerline cell.
    road_cells = set()
    for point in land:
        cells = footprint(point, ROAD_WIDTH)
        if cells <= land and all(abs(height(cell) - height(point)) <= 1 for cell in cells):
            road_cells.add(point)

    def distance_to_edge(point):
        x, z = point
        return min(x, z, cols - 1 - x, rows - 1 - z)

    edge = {point for point in road_cells if distance_to_edge(point) == 1}
    remaining = set(road_cells)
    corridor = set()
    for start in sorted(road_cells, key=lambda p: (p not in edge, p)):
        if start in remaining:
            component = set(walk_distances(start, road_cells, height))
            remaining.difference_update(component)
            if len(component) > len(corridor):
                corridor = component

    coverage["map_road_suitable_cells"] = len(road_cells)
    coverage["connected_suitable_cells"] = len(corridor)
    if len(corridor) < 2:
        return result

    shore = {point for point in land if water.intersection(neighbors(point))}
    shore_distance = nearest_shore(land, shore)
    woodland = set()
    if biome_map is not None:
        for x, z in land:
            biome = biome_map[z][x]
            if isinstance(biome, str) and any(name in biome for name in WOODED_BIOMES):
                woodland.add((x, z))
    street_penalties = dict.fromkeys(woodland, 2)
    for point, setback in shore_distance.items():
        if setback < 4:
            street_penalties[point] = street_penalties.get(point, 0) + 4 - setback

    centers = choose_buildable_areas(corridor, edge, cols, rows, shore_distance, height)
    align_junctions(centers, corridor, height)
    entry = min(corridor - set(centers), key=lambda p: (
        distance_to_edge(p), distance(p, centers[0]), p
    ), default=None)
    if entry is None:
        return result

    def add_road(kind, path, width, **details):
        roads.append({"type": kind, "width": width, "centerline": path, **details})
        for point in path:
            occupied_roads.update(footprint(point, width))

    def add_main_road(path):
        # Vary road width in continuous spans to avoid widening at every small gap.
        wide = set()
        for point in path:
            pad = footprint(point, MAIN_ROAD_WIDTH)
            if pad <= land and pad.isdisjoint(shore) and all(
                    abs(height(p) - height(point)) <= 1 for p in pad):
                wide.add(point)

        widths = []
        end = 0
        for fits, edges in groupby(a in wide and b in wide for a, b in zip(path, path[1:])):
            count = sum(1 for _ in edges)
            width = MAIN_ROAD_WIDTH if fits and count >= 8 else ROAD_WIDTH
            end += count
            if widths and widths[-1][0] == width:
                widths[-1] = width, end
            else:
                widths.append((width, end))

        start = 0
        for width, end in widths:
            add_road("main_street", path[start:end + 1], width)
            start = end

    backbone = through_street(entry, cols, rows, corridor - street_penalties.keys(), height)
    if backbone:
        add_main_road(backbone)
    for path in connect_buildable_areas(entry, centers, corridor, height, street_penalties, backbone):
        add_main_road(path)

    def border_access(point):
        return min((p for p in neighbors(point) if p in occupied_roads and distance_to_edge(p) == 0),
                   default=point)

    entrance = border_access(entry)
    destinations["town_entrance"] = entrance
    if backbone:
        destinations["town_exit"] = border_access(backbone[-1])

    elif entry in edge and max(rows, cols) >= 60:
        # Give the town another way in, using a walkable approach from a different edge.
        def boundary_sides(point):
            x, z = point
            return {i for i, on_side in enumerate((x == 1, x == cols - 2,
                                                   z == 1, z == rows - 2)) if on_side}

        network = {p for road in roads for p in road["centerline"]}
        portals = [p for p in edge & corridor if boundary_sides(p).isdisjoint(boundary_sides(entry))
                   and distance(p, entry) >= max(28, max(cols, rows) // 3)]
        if portals and network:
            def portal_score(point):
                to_district = min(distance(point, c) for c in centers)
                return (to_district - min(distance(point, entry), max(cols, rows)) // 3,
                        street_penalties.get(point, 0), point)

            portal = min(portals, key=portal_score)
            street = min(network, key=lambda p: (distance(portal, p), p))
            path, _ = route(portal, street, corridor, height, street_penalties)
            if path:
                join = next(i for i, p in enumerate(path) if p in network)
                if join:
                    add_main_road(path[:join + 1])
                destinations["town_exit"] = border_access(portal)

    def plot_candidate(road_cell, direction, frontage, depth, reserved=()):
        dx, dz = direction
        entrance = (road_cell[0] + dx, road_cell[1] + dz)
        cells = {
            (entrance[0] + dx * d - dz * side, entrance[1] + dz * d + dx * side)
            for d in range(depth)
            for side in range(-(frontage // 2), frontage - frontage // 2)
        }
        if (not cells <= land or not cells.isdisjoint(shore) or not cells.isdisjoint(occupied_plots)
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

    def local_route(start, end):
        """Keep a local street close to its endpoints and clear of reserved plots."""
        left, right = sorted((start[0], end[0]))
        top, bottom = sorted((start[1], end[1]))
        allowed = {
            (x, z)
            for x in range(left - 3, right + 4)
            for z in range(top - 3, bottom + 4)
            if (x, z) in corridor
            and footprint((x, z), ROAD_WIDTH).isdisjoint(occupied_plots)
            and ((x, z) not in occupied_roads
                 or min(distance((x, z), start), distance((x, z), end)) <= 1)
        }
        path, _ = route(start, end, allowed, height, street_penalties)
        return path

    def branch_plots(path, extra_reserved=()):
        reserved = set().union(*(footprint(p, ROAD_WIDTH) for p in path))
        reserved.update(extra_reserved)
        sites = []
        # Keep the end of each branch free for a possible street connection.
        for point in path[3:-2]:
            for access in neighbors(point):
                if access in occupied_roads:
                    continue
                for direction in DIRECTIONS:
                    candidate = plot_candidate(access, direction, 5, 6, reserved)
                    if candidate:
                        reserved.update(candidate[0])
                        sites.append((candidate, access))
        return sites

    if allow_bridge and shore:
        street_centers = {p for road in roads for p in road["centerline"]}

        def nearby_street(point):
            return min(street_centers, key=lambda p: (distance(point, p), p))

        def crossing_cost(option):
            path, _, _, span = option
            return 2 * span + distance(path[0], nearby_street(path[0]))

        options = bridge_options(shore, land, water, corridor, road_cells, height)
        # Try short crossings first, including the distance to the existing streets.
        for deck_path, deck_cells, deck_y, span in sorted(options, key=crossing_cost):
            start, end = deck_path[0], deck_path[-1]
            approach, _ = route(start, nearby_street(start), corridor, height, street_penalties)
            join = next(i for i, point in enumerate(approach) if point in street_centers)
            if join > 48:
                continue
            approach = approach[:join + 1]

            x, z = end
            nearby_land = {
                (i, j)
                for i in range(x - 30, x + 31)
                for j in range(z - 30, z + 31)
                if (i, j) in road_cells and (i, j) not in corridor
                and distance((i, j), end) <= 30
            }
            far_land = set(walk_distances(end, nearby_land, height))
            if len(far_land) < 60:
                continue
            close_to_landing = {p for p in far_land if distance(p, end) < 10}
            far_center = choose_buildable_areas(
                far_land, edge | close_to_landing, cols, rows, shore_distance, height
            )[0]
            far_path, _ = route(end, far_center, far_land, height, street_penalties)
            if len(far_path) > 49:
                continue
            reserved = deck_cells.union(*(footprint(p, ROAD_WIDTH) for p in approach))
            sites = branch_plots(far_path, reserved)
            if len(sites) < 2:
                continue

            if len(approach) > 1:
                add_road("collector_street", approach, ROAD_WIDTH)
            add_road("bridge", deck_path, ROAD_WIDTH, deck_y=deck_y, water_span=span)
            bridge_deck.update(dict.fromkeys(deck_cells, deck_y))
            add_road("collector_street", far_path, ROAD_WIDTH)
            corridor.update(walk_distances(end, road_cells, height))
            centers.append(far_center)
            for candidate, access in sites[:2]:
                add_plot("house", candidate, access)
            break

    def distance_to_center(point):
        return min(distance(point, center) for center in centers)

    def build_city_grid():
        street_points = {p for road in roads for p in road["centerline"]}
        street_edges = {
            tuple(sorted((a, b)))
            for road in roads
            for a, b in zip(road["centerline"], road["centerline"][1:])
        }
        collector_x = {x for x, _ in centers}
        collector_z = {z for _, z in centers}

        def add_grid_side(side):
            x, z = side[0]
            vertical = x == side[-1][0]
            collector = x in collector_x if vertical else z in collector_z
            kind = "collector_street" if collector else "side_street"
            start = 0
            for i, (a, b) in enumerate(zip(side, side[1:])):
                link = tuple(sorted((a, b)))
                if link in street_edges:
                    if i > start:
                        add_road(kind, side[start:i + 1], ROAD_WIDTH)
                    start = i + 1
                else:
                    street_edges.add(link)
            if start < len(side) - 1:
                add_road(kind, side[start:], ROAD_WIDTH)

        pending = survey_blocks(centers, rows, cols, corridor, land, shore, woodland, height)
        grid_points, frontage, protected = set(), set(), set()
        served = {}
        extend_service(served, street_points, corridor, height)
        # A compact, reasonably level site can support plots even where a block won't fit.
        sites = set()
        for z in range(5, rows - 5, 8):
            for x in range(5, cols - 5, 8):
                point = (x, z)
                pad = footprint(point, 5)
                if (point in corridor and pad <= land and pad.isdisjoint(shore)
                        and max(map(height, pad)) - min(map(height, pad)) <= 2):
                    sites.add(point)
        reserved = set().union(*(footprint(p, ROAD_WIDTH) for p in occupied_plots))
        required = len(corridor) * coverage_target / 100

        while len(served) < required:
            accepted = False
            waiting = []
            for candidate in pending:
                _, corners, sides, perimeter, street_zone, inside = candidate
                if (not inside.isdisjoint(occupied_roads) or not street_zone.isdisjoint(occupied_plots)
                        or not street_zone.isdisjoint(protected)):
                    continue
                if perimeter.isdisjoint(street_points):
                    waiting.append(candidate)
                    continue
                for side in sides:
                    add_grid_side(side)
                city_blocks.append({"corners": corners})
                street_points.update(perimeter)
                grid_points.update(perimeter)
                protected.update(inside)
                (left, top), _, (right, bottom), _ = corners
                # Protect the interior plus one cell for the half-width of a future collector.
                reserved.update(area(left + 2, top + 2, right - left - 3, bottom - top - 3))
                frontage.update(street_zone)
                frontage.update(p for q in perimeter for p in footprint(q, MAIN_ROAD_WIDTH)
                                if p in occupied_roads)
                extend_service(served, perimeter, corridor, height)
                accepted = True
                if len(served) >= required:
                    break
            pending = waiting
            if accepted:
                continue

            # Reach a new patch by a collector, then resume closed-block growth there.
            # This also serves narrow terraces on which a complete grid cannot fit.
            sites.difference_update(served)
            if not sites:
                break
            open_land = corridor - reserved
            nearest = nearest_streets(street_points, open_land, height)
            sites.intersection_update(nearest)

            def site_priority(point):
                x, z = point
                unserved = sum((i, j) in corridor and (i, j) not in served
                               for i in range(x - 12, x + 13, 4)
                               for j in range(z - 12, z + 13, 4))
                gap = distance(point, nearest[point])
                return (-unserved, abs(gap - 32), point)

            for site in sorted(sites, key=site_priority):
                sites.remove(site)
                path, _ = route(site, nearest[site], open_land, height, street_penalties)
                if not path:
                    continue
                join = next(i for i, p in enumerate(path) if p in street_points)
                path = path[:join + 1]
                if len(branch_plots(path)) < 2:
                    continue
                add_road("collector_street", path, ROAD_WIDTH)
                street_edges.update(tuple(sorted((a, b))) for a, b in zip(path, path[1:]))
                street_points.update(path)
                centers.append(site)
                extend_service(served, path, corridor, height)
                break
            else:
                break
        return grid_points, frontage

    grid_points, grid_frontage = build_city_grid()
    for number, center in enumerate(centers, start=1):
        destinations[f"district_{number}"] = center
    junctions = set(centers)
    for road in roads:
        if road["type"] in ("main_street", "collector_street"):
            junctions.update(road["centerline"][4:-4:9])

    branch_ends = []
    for junction in sorted(junctions, key=lambda p: (distance_to_center(p), p)):
        if junction in grid_points or distance_to_center(junction) > 26:
            continue
        x, z = junction
        best_branch = None
        for dx, dz in DIRECTIONS:
            for length in (12, 8):
                end = (x + length * dx, z + length * dz)
                # Leave a row of frontage between a new dead end and the next street.
                if not footprint(end, 11).isdisjoint(occupied_roads):
                    continue
                path = local_route(junction, end)
                if not path or len(path) > length + 5:
                    continue
                sites = branch_plots(path)
                if len(sites) < 2:
                    continue
                score = (len(sites), -len(path))
                if best_branch is None or score > best_branch[0]:
                    best_branch = (score, path, sites[:2])
        if best_branch:
            _, path, sites = best_branch
            add_road("side_street", path, ROAD_WIDTH)
            branch_ends.append(path[-1])
            for candidate, access in sites:
                add_plot("house", candidate, access)

    # A connection between branches earns its place when it shortens an existing walk.
    for a, b in sorted(combinations(branch_ends, 2), key=lambda pair: (distance(*pair), pair)):
        gap = distance(a, b)
        if not 6 <= gap <= 20:
            continue
        path = local_route(a, b)
        if path and len(path) - 1 <= gap + 6:
            comparable_walks = walk_distances(a, occupied_roads, road_height, len(path) + 6)
            if b not in comparable_walks:
                add_road("local_link", path, ROAD_WIDTH)

    street_frontage = occupied_roads.copy()

    # Make dry approaches to the bank, then join compatible approaches along the water.
    if shore:
        footpath_land = land - occupied_plots
        walking_area = footpath_land | bridge_deck.keys()
        reachable_bank = shore & walk_distances(entrance, walking_area, road_height).keys()
        connected_roads = set(walk_distances(entrance, occupied_roads, road_height))
        bank_accesses = []
        for center in centers:
            banks = sorted(
                (p for p in reachable_bank
                 if distance(p, center) <= 48 and all(distance(p, other) >= 16 for other in bank_accesses)),
                key=lambda p: (distance(p, center), p),
            )
            for bank in banks[:12]:
                path, _ = route(bank, center, footpath_land, height)
                if not path:
                    continue
                join = next(i for i, p in enumerate(path) if p in connected_roads)
                if join > 63:
                    continue
                if join > 0:
                    approach = path[:join + 1]
                    add_road("waterfront_path", approach, 1)
                    connected_roads.update(approach)
                bank_accesses.append(bank)
                break

        if bank_accesses:
            destinations["dock_approach"] = bank_accesses[0]
        bank_strip = {p for p in footpath_land if shore_distance.get(p, 4) <= 3}
        for a, b in sorted(combinations(bank_accesses, 2), key=lambda pair: (distance(*pair), pair)):
            path, _ = route(a, b, bank_strip, height)
            if path and len(path) - 1 <= 2 * distance(a, b):
                if b not in walk_distances(a, occupied_roads, road_height, len(path) - 1):
                    add_road("waterfront_path", path, 1)

    reachable = {p: steps for p, steps in walk_distances(entrance, street_frontage, road_height).items()
                 if p in land}
    for road_cell in sorted(reachable, key=lambda p: (reachable[p], p)):
        if road_cell in grid_frontage or distance_to_center(road_cell) < 9:
            continue
        for direction in DIRECTIONS:
            candidate = plot_candidate(road_cell, direction, 9, 10)
            if candidate:
                add_plot("farm", candidate, road_cell)
                destinations["farm"] = candidate[1]
                break
        if "farm" in destinations:
            break

    nearby = (p for p in reachable if p in grid_frontage or distance_to_center(p) <= 32)
    for road_cell in sorted(nearby, key=lambda p: (distance_to_center(p), p)):
        for direction in DIRECTIONS:
            candidate = plot_candidate(road_cell, direction, 5, 6)
            if candidate:
                add_plot("house", candidate, road_cell)

    vehicle_centers = {p for road in roads if road["type"] != "waterfront_path"
                       for p in road["centerline"]}
    served = {}
    extend_service(served, vehicle_centers, corridor, height)
    coverage.update(connected_suitable_cells=len(corridor), served_cells=len(served),
                    served_percent=round(100 * len(served) / len(corridor), 1))
    return result


def demo_terrain(kind="river"):
    if kind == "flat":
        width, depth = 160, 128
        return {
            "heightmap": [[64] * width for _ in range(depth)],
            "biome_map": [["plains"] * width for _ in range(depth)],
        }
    width, depth = 64, 44
    water = [[width - 10 + (z // 8) % 2 <= x for x in range(width)] for z in range(depth)]
    heights = [[60 if water[z][x] else 64 + (z < 5) for x in range(width)]
               for z in range(depth)]
    biomes = [["river" if cell else "plains" for cell in row] for row in water]
    return {"heightmap": heights, "biome_map": biomes, "water_mask": water}


def write_preview(path, terrain, layout):
    """Draw the exact road widths and plot footprints into a standalone RGB PNG."""
    heights, biomes = terrain["heightmap"], terrain["biome_map"]
    wet = terrain.get("water_mask")
    rows, cols = len(heights), len(heights[0])
    pixels = []
    for z, row in enumerate(heights):
        colors = []
        for x, level in enumerate(row):
            name = biomes[z][x] if biomes is not None else None
            biome = name.split(":")[-1] if isinstance(name, str) else ""
            is_wet = wet[z][x] if wet is not None else biome in WATER_BIOMES
            if is_wet:
                colors.append((53, 103, 132))
                continue
            forest = any(word in biome for word in WOODED_BIOMES)
            base = (117, 151, 107) if forest else (165, 187, 143)
            shade = 4 * (row[max(0, x - 1)] - level) + 7 * (heights[max(0, z - 1)][x] - level)
            shade = max(-35, min(28, shade))
            colors.append(tuple(channel + shade for channel in base))
        pixels.append(colors)

    for plot in layout["plots"]:
        (left, top), _, (right, bottom), _ = plot["polygon"]
        for z in range(top, bottom):
            for x in range(left, right):
                border = x in (left, right - 1) or z in (top, bottom - 1)
                tint = (204, 209, 162) if border else (172, 190, 145)
                pixels[z][x] = tuple((a + 2 * b) // 3 for a, b in zip(pixels[z][x], tint))

    inks = {"waterfront_path": (247, 192, 63), "side_street": (224, 203, 166),
            "local_link": (224, 203, 166), "collector_street": (207, 128, 85),
            "main_street": (255, 242, 207), "bridge": (208, 166, 213)}
    for kind, color in inks.items():
        for street in layout["roads"]:
            if street["type"] == kind:
                for point in street["centerline"]:
                    for x, z in footprint(point, street["width"]):
                        pixels[z][x] = color

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    scale = max(1, min(8, 1024 // max(rows, cols)))
    scanlines = bytearray()
    for row in pixels:
        line = b"\0" + b"".join(bytes(color) * scale for color in row)
        scanlines.extend(line * scale)
    header = struct.pack(">IIBBBBB", cols * scale, rows * scale, 8, 2, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                     + chunk(b"IDAT", zlib.compress(scanlines)) + chunk(b"IEND", b""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("terrain", nargs="?", type=Path)
    parser.add_argument("--demo", choices=("river", "flat"), nargs="?", const="river",
                        help="Use the built-in river map or flat city map.")
    parser.add_argument("--bridge", action="store_true", help="Plan a bridge if a suitable crossing exists.")
    parser.add_argument("--coverage", type=int, choices=range(1, 101), metavar="1-100",
                        default=DEFAULT_COVERAGE, help="Target percent of connected road-suitable land "
                        "within 12 walking blocks of a street (default: 85).")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--preview", type=Path, metavar="MAP.png",
                        help="Also write a top-down PNG you can open directly.")
    args = parser.parse_args()
    if args.preview and (args.preview.suffix.lower() != ".png"
                         or args.preview.resolve() == args.output.resolve()):
        parser.error("Use a separate .png file for --preview.")
    if bool(args.demo) == (args.terrain is not None):
        parser.error("Choose either a terrain JSON file or --demo.")
    if args.demo:
        terrain = demo_terrain(args.demo)
    else:
        opener = gzip.open if args.terrain.suffix.lower() == ".gz" else open
        with opener(args.terrain, "rt", encoding="utf-8") as source:
            terrain = json.load(source)
    layout = plan_layout(
        terrain["heightmap"], terrain["biome_map"], terrain.get("water_mask"),
        allow_bridge=args.bridge, coverage_target=args.coverage,
    )
    if "origin_xz" in terrain:
        layout["origin_xz"] = terrain["origin_xz"]
    args.output.write_text(json.dumps(layout, indent=2) + "\n")
    if args.preview:
        write_preview(args.preview, terrain, layout)
    print(f"Generated {len(layout['roads'])} roads and {len(layout['plots'])} plots.")
    coverage = layout["coverage"]
    print(f"Street coverage {coverage['served_percent']}% "
          f"({coverage['served_cells']}/{coverage['connected_suitable_cells']} suitable cells, "
          f"target {coverage['target_percent']}%).")


if __name__ == "__main__":
    main()
