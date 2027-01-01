"""Plan roads and plots from a terrain grid using only the Python standard library.

Run: python gdmc_stage2.py --demo --output layout.json
Run the flat-city example with --demo flat, or a synthetic island with --random-map --seed 42.
Or:  python gdmc_stage2.py terrain.json --output layout.json
Use --demo valley --postwar for two settlements with one guarded supply road.
Use --bridge to allow one crossing where both banks support a road.
Use --coverage 90 to request wider coverage and --preview town.png for the street map.
Use --stage-maps plan.svg for terrain areas, regional connections and the final town.
Use --road-map roads.html to explore the elevation of the entire built network.
Use --route X1 Z1 X2 Z2 to compare a proposed three-block-wide alignment on this map.

Input JSON contains heightmap[z][x], biome_map[z][x], and optionally
water_mask[z][x]. Supply the mask for accurate shorelines because a river
biome can include dry land. Coordinates in the output are [x, z], relative
to the input grid. Plot polygons use exclusive right and bottom edges.
"""

import argparse
import gzip
import json
import math
import random
from collections import deque
from itertools import combinations, groupby
from pathlib import Path

from gdmc_maps import AREA_COLORS, LOT_COLORS, png_bytes, write_stage_maps
from gdmc_mountains import connect_benches, scarce_bench_space, survey_benches
from gdmc_regions import (DIRECTIONS, MOUNTAIN_BIOMES, WOODED_BIOMES, area, distance, identify_sea,
                          map_regions, neighbors, reference_elevation, regional_metrics, regional_network,
                          route, survey_terrain, walk_distances)
from gdmc_routing import cost_field, edge_key, elevation_profile, path_cost, survey_edges, trace, with_site_costs

ROAD_WIDTH = 3
MAIN_ROAD_WIDTH = 5
BLOCK_WIDTH, BLOCK_DEPTH = 18, 16
MAX_BRIDGE_SPAN = 14
SERVICE_RADIUS = 12
DEFAULT_COVERAGE = 85
MAX_ROAD_RELIEF = 15
MAX_SITE_RELIEF = 11
TERRAIN_RANK = {"plain": 0, "woodland": 1, "waterfront": 2, "hills": 3, "mountain": 4}
WATER_BIOMES = {
    "river", "frozen_river", "ocean", "deep_ocean", "warm_ocean",
    "lukewarm_ocean", "cold_ocean", "frozen_ocean", "deep_cold_ocean",
    "deep_frozen_ocean", "deep_lukewarm_ocean", "deep_warm_ocean", "lake",
}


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


def extend_service(distances, streets, corridor, height):
    """Update walking distances from vehicle centerlines through the supplied ground."""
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


def nearest_streets(streets, corridor, region_at, weights):
    """Find the cheapest connected street to reach on the same side of district barriers."""
    nearest = {p: p for p in sorted(streets) if p in corridor}
    _, parents, _ = cost_field(nearest, corridor, weights, region_at=region_at)
    for point in parents:
        chain = []
        while point not in nearest:
            chain.append(point)
            point = parents[point]
        nearest.update(dict.fromkeys(chain, nearest[point]))
    return nearest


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


def bridge_options(shore, land, water, corridor, road_cells, height, sea):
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
            if cells.isdisjoint(sea) and all((point in land and height(point) == deck_y)
                   or (point in water and height(point) < deck_y) for point in cells):
                yield path, cells, deck_y, span


def survey_blocks(number, hub, territory, plains, shore, height, region_at, weights):
    """Find complete street blocks with walkable perimeters and usable lot interiors."""
    # Anchor a separate street grid at the junction of each plains region.
    origin_x, origin_z = hub
    min_x, max_x = min(x for x, _ in territory), max(x for x, _ in territory)
    min_z, max_z = min(z for _, z in territory), max(z for _, z in territory)
    start_x = min_x - (min_x - origin_x) % BLOCK_WIDTH
    start_z = min_z - (min_z - origin_z) % BLOCK_DEPTH

    def cross_street(axis, row):
        if (axis - origin_x) // BLOCK_WIDTH % 2 == 0:
            return axis
        return axis + (3 if row % 2 else -3)

    surveyed_sides = {}

    def follows_ground(side):
        key = tuple(sorted((side[0], side[-1])))
        if key not in surveyed_sides:
            direct = path_cost(side, weights)
            lower_bound = len(side) - 1 + 6 * abs(height(key[0]) - height(key[1]))
            best = lower_bound
            if direct > lower_bound:
                _, best = route(*key, territory, height, weights=weights)
            surveyed_sides[key] = direct == best
        return surveyed_sides[key]

    pending = []
    for z in range(start_z, max_z - BLOCK_DEPTH + 1, BLOCK_DEPTH):
        row = (z - origin_z) // BLOCK_DEPTH
        for x in range(start_x, max_x, BLOCK_WIDTH):
            left, right = cross_street(x, row), cross_street(x + BLOCK_WIDTH, row)
            bottom = z + BLOCK_DEPTH
            corners = [(left, z), (right, z), (right, bottom), (left, bottom)]
            sides = [straight_line(a, b) for a, b in zip(corners, corners[1:] + corners[:1])]
            perimeter = {p for side in sides for p in side}
            if not perimeter <= territory:
                continue
            zone = area(left - 1, z - 1, right - left + 3, BLOCK_DEPTH + 3)
            if not zone <= plains or not zone.isdisjoint(shore):
                continue
            if any(region_at(p) != number for p in zone):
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
            if not all(follows_ground(side) for side in sides):
                continue
            street_zone = set().union(*(footprint(p, ROAD_WIDTH) for p in perimeter))
            inside = area(left + 3, z + 3, right - left - 5, BLOCK_DEPTH - 5)
            priority = distance((mid_x, mid_z), hub)
            pending.append((priority, corners, sides, perimeter, street_zone, inside))
    return pending


def building_limits(cells, height, kinds, relief, *, surveyed_bench=False):
    """Apply the most restrictive terrain and slope found anywhere under the building site."""
    levels = [height(p) for p in cells]
    site_rise = max(levels) - min(levels)
    if site_rise > 2 or (not surveyed_bench and any(relief[p] > MAX_SITE_RELIEF for p in cells)):
        return None
    terrain = max((kinds[p] for p in cells), key=TERRAIN_RANK.__getitem__)
    if terrain in ("mountain", "hills"):
        if site_rise > 1:
            return None
        floors, blocks = 1, 5
    elif terrain == "plain" and site_rise <= 1:
        floors, blocks = 3, 12
    else:
        floors, blocks = 2, 8
    return {"terrain": terrain, "site_relief_blocks": site_rise,
            "max_floors": floors, "max_height_blocks": blocks}


def requested_road(endpoints, road_cells, weights, links, occupied_plots, surface_height):
    """Find a three-wide alignment anywhere on the map while respecting final lots and decks."""
    start, goal = map(tuple, endpoints)
    allowed = road_cells.copy()
    decks = [link["deck"] for link in links if link["kind"] == "bridge"]
    if decks:
        # Shore and water deck cells can be entered only along the surveyed bridge.
        weights = {edge: cost for edge, cost in weights.items() if edge[0] in allowed and edge[1] in allowed}
        for deck in decks:
            allowed.update(deck)
            weights.update({edge_key(a, b): 1 for a, b in zip(deck, deck[1:])})
    allowed.difference_update(q for p in occupied_plots for q in footprint(p, ROAD_WIDTH))
    answer = {"start": start, "goal": goal, "width": ROAD_WIDTH, "centerline": []}
    blocked = [label for label, p in (("start", start), ("goal", goal)) if p not in allowed]
    if blocked:
        return dict(answer, status="unsuitable_endpoint", blocked_endpoints=blocked)
    path, cost = route(start, goal, allowed, surface_height, weights=weights)
    if not path:
        return dict(answer, status="unreachable")
    return dict(answer, status="found", centerline=path, length_blocks=len(path) - 1,
                cost=cost, elevation=elevation_profile(path, surface_height))


def plan_layout(heightmap, biome_map, water_mask=None, *, allow_bridge=False,
                coverage_target=DEFAULT_COVERAGE, shortcut_budget=None, route_between=None,
                postwar=False, blocked_mask=None, score_maps=None, prepare=False, tree_mask=None):
    """Return road segments, buildable plots, and selected road destinations."""
    if not 0 < coverage_target <= 100:
        raise ValueError("Coverage must be greater than zero and at most 100 percent.")
    if shortcut_budget is not None and shortcut_budget < 0:
        raise ValueError("The regional shortcut budget must be nonnegative.")
    if not heightmap or not heightmap[0]:
        raise ValueError("The heightmap must be a nonempty grid.")
    rows, cols = len(heightmap), len(heightmap[0])
    if postwar and (allow_bridge or shortcut_budget is not None or route_between is not None):
        raise ValueError("Postwar planning chooses a single overland road. Omit bridges, shortcuts and custom routes.")
    if not postwar and blocked_mask is not None:
        raise ValueError("The blocked mask requires postwar planning.")
    if prepare and not postwar:
        raise ValueError("Site preparation requires postwar planning.")
    if tree_mask is not None and not prepare:
        raise ValueError("Tree locations require site preparation.")
    for grid in (heightmap, biome_map, water_mask, blocked_mask, tree_mask):
        if grid is not None and (len(grid) != rows or any(len(row) != cols for row in grid)):
            raise ValueError("All terrain grids must have the same rectangular shape.")

    def height(point):
        x, z = point
        return heightmap[z][x]

    def biome(point):
        x, z = point
        name = biome_map[z][x] if biome_map is not None else None
        return name.split(":")[-1] if isinstance(name, str) else ""

    def is_water(x, z):
        if water_mask is not None:
            return water_mask[z][x]
        return biome((x, z)) in WATER_BIOMES

    blocked = {(x, z) for z, row in enumerate(blocked_mask or [])
               for x, value in enumerate(row) if value}
    land = set()
    water = set()
    for z in range(rows):
        for x in range(cols):
            (water if is_water(x, z) else land).add((x, z))

    sea, sea_surrounded = identify_sea(rows, cols, water, biome)
    shore = {point for point in land if water.intersection(neighbors(point))}
    shore_distance = nearest_shore(land, shore)
    datum = reference_elevation(land, sea, height)
    kinds, relief = survey_terrain(land, height, biome, shore_distance, sea, baseline=datum)
    roads, plots, city_blocks = [], [], []
    occupied_roads, occupied_plots = set(), set()
    bridge_deck = {}
    destinations = {}
    result = {"roads": roads, "plots": plots, "destinations": destinations, "city_blocks": city_blocks}
    result.update(mountain_sites=[], mountain_benches_surveyed=0, regional_metrics=regional_metrics([], [], {}))
    result["landscape"] = {"surrounded_by_sea": sea_surrounded, "sea_cells": len(sea),
                           "entrance_kind": None, "reference_y": datum}

    coverage = {
        "target_percent": coverage_target, "walking_radius": SERVICE_RADIUS,
        "map_road_suitable_cells": 0, "connected_suitable_cells": 0,
        "served_cells": 0, "served_percent": 0.0,
        "dry_land_cells": len(land), "served_dry_land_cells": 0, "served_dry_land_percent": 0.0,
    }
    result["coverage"] = coverage

    def road_height(point):
        return bridge_deck.get(point, height(point))

    # A road needs a dry, walkable footprint around every centerline cell.
    road_cells = set()
    for point in land:
        cells = footprint(point, ROAD_WIDTH)
        if cells <= land and cells.isdisjoint(blocked):
            levels = [height(q) for q in cells]
            low, high = min(levels), max(levels)
            if (low >= height(point) - 1 and high <= height(point) + 1
                    and (high - low <= 1 or all(relief[q] <= MAX_ROAD_RELIEF for q in cells))):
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

    region_grid, regions, territories = map_regions(
        rows, cols, land, height, kinds, road_cells, corridor
    )
    for region in regions:
        region["access"] = None
    result.update(region_map=region_grid, regions=regions, region_connections=[], region_root=None)

    def region_at(p):
        return region_grid[p[1]][p[0]]

    # A small terrain patch may have been absorbed into a neighboring district.
    # Both the physical site and the district's rules apply to roads and lots.
    district_kinds = {r["id"]: r["terrain"] for r in regions}
    site_kinds = {p: max(kinds[p], district_kinds[region_at(p)], key=TERRAIN_RANK.__getitem__)
                  for p in land}
    # A level valley floor next to a tall cliff can have high surrounding relief.
    mountain_ground = {p for p in land if site_kinds[p] == "mountain"
                       and (height(p) >= datum + 8 or any(word in biome(p) for word in MOUNTAIN_BIOMES))}
    benches = [] if postwar else survey_benches(land, mountain_ground, height)
    result["mountain_benches_surveyed"] = len(benches)
    if len(corridor) < 2 and route_between is None and not postwar:
        return result
    plains = {p for p in land if site_kinds[p] == "plain"}
    travel, foot_weights = survey_edges(land, height)
    street_penalties = {p: 2 * any(word in biome(p) for word in WOODED_BIOMES)
                        + max(0, 4 - shore_distance.get(p, 4)) for p in road_cells}
    trees = set()
    if prepare and tree_mask is not None:
        trees = {(x, z) for z, row in enumerate(tree_mask) for x, value in enumerate(row)
                 if value and (x, z) in land and (x, z) not in blocked}
        # Price each affected trunk across the full width of a cart lane.
        for tree in trees:
            for p in footprint(tree, ROAD_WIDTH):
                if p in street_penalties:
                    street_penalties[p] += 2
        foot_weights = with_site_costs(foot_weights, {p: 4 for p in trees})
    street_weights = with_site_costs(travel, street_penalties)

    if postwar:
        from gdmc_postwar import Survey, plan_settlements

        def limits(pad):
            return building_limits(pad, height, site_kinds, relief)

        survey = Survey(land - blocked, water - sea - blocked, road_cells, height, biome, relief,
                        limits, region_at, street_weights, foot_weights, prepare, trees)
        plan_settlements(result, survey, score_maps)
        if result["roads"]:
            start = result["postwar"]["village"]
            corridor = walk_distances(start, road_cells, height)
            vehicle = {p for road in result["roads"] if road["width"] > 1 for p in road["centerline"]}
            served, dry = {}, {}
            extend_service(served, vehicle, corridor, height)
            extend_service(dry, vehicle, survey.land, height)
            coverage.update(connected_suitable_cells=len(corridor), served_cells=len(served),
                            served_percent=round(100 * len(served) / len(corridor), 1),
                            served_dry_land_cells=len(dry),
                            served_dry_land_percent=round(100 * len(dry) / len(land), 1))
        return result

    def finish():
        if route_between is not None:
            result["requested_road"] = requested_road(route_between, road_cells, street_weights,
                                                     result["region_connections"], occupied_plots, road_height)
        return result

    if len(corridor) < 2:
        return finish()
    guarded = scarce_bench_space(benches)
    regional_penalties = street_penalties.copy()
    for p in guarded & road_cells:
        regional_penalties[p] += 50
    regional_weights = with_site_costs(travel, regional_penalties) if guarded else street_weights
    for region in regions:
        hub = region["junction"]
        if hub in guarded:
            options = territories[region["id"]] - guarded
            if options:
                region["junction"] = min(options, key=lambda p: (distance(p, hub), relief[p], p))

    def add_road(kind, path, width, **details):
        crossed = [i for i, _ in groupby(map(region_at, path)) if i]
        surface = (lambda p: details["deck_y"]) if kind == "bridge" else height
        roads.append({"type": kind, "width": width, "centerline": path, "regions": crossed,
                      "elevation": elevation_profile(path, surface), **details})
        for point in path:
            occupied_roads.update(footprint(point, width))

    def add_main_road(path):
        # Vary road width in continuous spans to avoid widening at every small gap.
        wide = set()
        for point in path:
            pad = footprint(point, MAIN_ROAD_WIDTH)
            if pad <= plains and all(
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
        if abs(height(entrance) - height(road_cell)) > 1:
            return None
        limits = building_limits(cells, height, site_kinds, relief)
        return (cells, entrance, limits) if limits else None

    def add_plot(kind, candidate, road_cell):
        cells, entrance, limits = candidate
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
            "region": region_at(entrance),
            "building_limits": limits,
        })
        occupied_plots.update(cells)
        return plots[-1]

    def local_route(start, end):
        """Keep a local street close to its endpoints and clear of reserved plots."""
        number = region_at(start)
        if end not in territories[number]:
            return []
        left, right = sorted((start[0], end[0]))
        top, bottom = sorted((start[1], end[1]))
        margin = max(4, min(12, distance(start, end) // 2 + 2))
        allowed = {
            (x, z)
            for x in range(left - margin, right + margin + 1)
            for z in range(top - margin, bottom + margin + 1)
            if (x, z) in territories[number]
            and footprint((x, z), ROAD_WIDTH).isdisjoint(occupied_plots)
            and ((x, z) not in occupied_roads
                 or min(distance((x, z), start), distance((x, z), end)) <= 1)
        }
        path, _ = route(start, end, allowed, height, weights=street_weights)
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

    crossings = bridge_options(shore, land, water, corridor, road_cells, height, sea) if allow_bridge else ()
    root, active, links, bridge_plots, hub_costs = regional_network(
        regions, territories, corridor, height, regional_weights, travel, crossings, branch_plots,
        footprint, shortcut_budget
    )
    result.update(region_root=root, region_connections=links)
    if root is None:
        return finish()
    hubs = {r["id"]: r["junction"] for r in regions if r["id"] in active}
    centers = [hubs[root]] + [hubs[i] for i in sorted(active - {root})]
    town_land = set().union(*(territories[i] for i in active))
    home_land = town_land & corridor
    if not links and len(home_land) == 1:
        regions[root - 1]["status"] = "unconnected"
        result["region_root"] = None
        return finish()
    trunk_edges, trunk_points = set(), set()

    def add_trunk(path, narrow=False):
        # Several connections can use the same approach to a junction. Pave it once.
        def pave(section):
            if narrow:
                add_road("collector_street", section, ROAD_WIDTH)
            else:
                add_main_road(section)

        start = 0
        for i, (a, b) in enumerate(zip(path, path[1:])):
            edge_key = tuple(sorted((a, b)))
            if edge_key in trunk_edges:
                if i > start:
                    pave(path[start:i + 1])
                start = i + 1
            else:
                trunk_edges.add(edge_key)
        if len(path) - 1 > start:
            pave(path[start:])
        trunk_points.update(path)

    for link in links:
        path = link["centerline"]
        if link["kind"] == "land":
            add_trunk(path)
            continue
        left, right = link["gateways"]
        deck = link["deck"]
        add_trunk(path[:path.index(left) + 1], narrow=True)
        add_road("bridge", deck, ROAD_WIDTH, deck_y=link["deck_y"], water_span=link["water_span"])
        for point in deck:
            bridge_deck.update(dict.fromkeys(footprint(point, ROAD_WIDTH), link["deck_y"]))
        add_trunk(path[path.index(right):], narrow=True)
        corridor.update(walk_distances(right, road_cells, height))

    # Attach entrances within their own region. Neighboring regions meet at the selected gates.
    def attach_portal(portal):
        number = region_at(portal)
        path, _ = route(portal, hubs[number], territories[number], height, weights=regional_weights)
        if len(path) == 1 and not trunk_points:
            adjacent = min(p for p in neighbors(portal) if p in territories[number]
                           and abs(height(p) - height(portal)) <= 1)
            path = [portal, adjacent]
        join = next((i for i, p in enumerate(path) if p in trunk_points), len(path) - 1)
        add_trunk(path[:join + 1])
        return min((p for p in neighbors(portal) if p in occupied_roads and distance_to_edge(p) == 0),
                   default=portal)

    choices = home_land - set(centers) or home_land
    if sea_surrounded:
        landings = []
        for bank in shore:
            if not any(q in sea and abs(height(bank) - height(q)) <= 2 for q in neighbors(bank)):
                continue
            for p in neighbors(bank):
                if p in home_land and abs(height(p) - height(bank)) <= 1:
                    landings.append((hub_costs[p] + 2 * relief[p], relief[p], p, bank))
        if landings:
            _, _, entry, entrance = min(landings)
            attach_portal(entry)
            destinations["coastal_landing"] = entrance
            result["landscape"]["entrance_kind"] = "coastal_landing"
        else:
            entry = min(choices, key=lambda p: (distance(p, hubs[root]), p))
            entrance = attach_portal(entry)
            result["landscape"]["entrance_kind"] = "inland"
    else:
        entry = min(choices, key=lambda p: (distance_to_edge(p), hub_costs[p], p))
        entrance = attach_portal(entry)
        result["landscape"]["entrance_kind"] = "map_edge" if distance_to_edge(entrance) == 0 else "inland"
    destinations["town_entrance"] = entrance
    if entry in edge and max(rows, cols) >= 60:
        def boundary_sides(point):
            x, z = point
            return {i for i, on_side in enumerate((x == 1, x == cols - 2,
                                                   z == 1, z == rows - 2)) if on_side}
        portals = [p for p in edge & home_land if boundary_sides(p).isdisjoint(boundary_sides(entry))
                   and distance(p, entry) >= max(28, max(cols, rows) // 3)]
        if portals:
            portal = min(portals, key=lambda p: (hub_costs[p]
                         - min(distance(p, entry), max(cols, rows)) // 3, p))
            destinations["town_exit"] = attach_portal(portal)

    for candidate, access in bridge_plots:
        add_plot("house", candidate, access)

    result["regional_metrics"] = regional_metrics(links, [hubs[i] for i in sorted(active)], travel)
    for link in links:
        link["elevation"] = elevation_profile(link["centerline"], road_height)
    for mode, pad, door, access, path in connect_benches(
            benches, land, road_cells, height, street_weights, foot_weights,
            roads, occupied_roads, occupied_plots, footprint):
        cells = area(*pad[:4])
        limits = building_limits(cells, height, site_kinds, relief, surveyed_bench=True)
        if len(path) > 1:
            add_road("mountain_road" if mode == "road" else "mountain_trail",
                     path, ROAD_WIDTH if mode == "road" else 1)
        plot = add_plot("house", (cells, door, limits), access)
        plot.update(site_type="mountain_bench", access_mode=mode)
        profile = [height(p) for p in path]
        climbs = [b - a for a, b in zip(profile, profile[1:])]
        gateways = [{"regions": [region_at(a), region_at(b)], "cells": [a, b]}
                    for a, b in zip(path, path[1:]) if region_at(a) != region_at(b)]
        result["mountain_sites"].append({
            "plot_id": plot["id"], "region": region_at(door), "elevation_range_y": list(pad[4:]),
            "blocks_above_reference": height(door) - datum,
            "access_mode": mode, "centerline": path, "profile_y": profile, "gateways": gateways,
            "length_blocks": len(path) - 1, "ascent_blocks": sum(v for v in climbs if v > 0),
            "descent_blocks": -sum(v for v in climbs if v < 0),
        })

    def distance_to_center(point):
        return min(distance(point, center) for center in centers)

    def build_city_grid():
        street_points = {p for road in roads if road["width"] > 1 for p in road["centerline"]}
        street_edges = {
            tuple(sorted((a, b)))
            for road in roads if road["width"] > 1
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

        pending = []
        for region in regions:
            i = region["id"]
            if i in active and region["terrain"] == "plain":
                pending.extend(survey_blocks(i, hubs[i], territories[i], plains, shore, height,
                                             region_at, street_weights))
        pending.sort(key=lambda block: (block[0], block[1][0]))
        grid_points, frontage, protected = set(), set(), set()
        served = {}
        extend_service(served, street_points, corridor, height)
        # A compact, reasonably level site can support plots even where a block won't fit.
        sites = set()
        for z in range(5, rows - 5, 8):
            for x in range(5, cols - 5, 8):
                point = (x, z)
                pad = footprint(point, 5)
                if (point in town_land and relief[point] <= MAX_SITE_RELIEF and pad <= land and pad.isdisjoint(shore)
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
                city_blocks.append({"corners": corners, "region": region_at(corners[0])})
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
            open_land = town_land - reserved
            nearest = nearest_streets(street_points, open_land, region_at, street_weights)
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
                path, _ = route(site, nearest[site], open_land & territories[region_at(site)], height, weights=street_weights)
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
                score = (len(sites), -path_cost(path, street_weights), -len(path))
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

    street_frontage = {q for road in roads if road["width"] > 1
                       for p in road["centerline"] for q in footprint(p, road["width"])}

    # Make dry approaches to the bank, then join compatible approaches along the water.
    if shore:
        footpath_land = land - occupied_plots
        trails = {i: set() for i in active}
        for p in footpath_land:
            if region_at(p) in trails:
                trails[region_at(p)].add(p)
        walking_area = footpath_land | bridge_deck.keys()
        reachable_bank = shore & walk_distances(entrance, walking_area, road_height).keys()
        connected_roads = set(walk_distances(entrance, occupied_roads, road_height))
        bank_accesses = []
        for center in centers:
            district = trails[region_at(center)]
            banks = {p for p in reachable_bank if p in district and distance(p, center) <= 48
                     and all(distance(p, other) >= 16 for other in bank_accesses)}
            if banks:
                costs, parents, _ = cost_field(connected_roads, district, foot_weights)
                for bank in sorted(banks & costs.keys(), key=lambda p: (costs[p], distance(p, center), p)):
                    approach = trace(parents, bank)
                    if len(approach) > 64:
                        continue
                    if len(approach) > 1:
                        add_road("waterfront_path", approach, 1)
                        connected_roads.update(approach)
                    bank_accesses.append(bank)
                    break

        if bank_accesses:
            destinations["dock_approach"] = bank_accesses[0]
        bank_strip = {p for p in footpath_land if shore_distance.get(p, 4) <= 3}
        for a, b in sorted(combinations(bank_accesses, 2), key=lambda pair: (distance(*pair), pair)):
            if region_at(a) != region_at(b):
                continue
            path, _ = route(a, b, bank_strip & trails[region_at(a)], height, weights=foot_weights)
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

    for region in regions:
        region["junction_reachable"] = region["junction"] in reachable
        if region["junction_reachable"]:
            region["access"] = "road"
    for site in result["mountain_sites"]:
        region = regions[site["region"] - 1]
        if region["access"] != "road":
            region["access"] = site["access_mode"]
    vehicle_centers = {p for road in roads if road["width"] > 1
                       for p in road["centerline"]}
    served = {}
    extend_service(served, vehicle_centers, corridor, height)
    coverage.update(connected_suitable_cells=len(corridor), served_cells=len(served),
                    served_percent=round(100 * len(served) / len(corridor), 1))
    served_land = {}
    extend_service(served_land, vehicle_centers, land, height)
    coverage.update(served_dry_land_cells=len(served_land),
                    served_dry_land_percent=round(100 * len(served_land) / len(land), 1))
    return finish()


def demo_terrain(kind="river"):
    if kind == "valley":
        from gdmc_postwar import valley_terrain
        return valley_terrain()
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


def random_terrain(seed):
    """Generate one sea-framed island with a ridge, gentler lowlands and an inland lake."""
    rng = random.Random(seed)
    width = depth = 256
    cx, cz = (128 + rng.randint(-3, 3) for _ in range(2))
    rx, rz = rng.randint(94, 99), rng.randint(90, 97)
    phases = [rng.uniform(0, math.tau) for _ in range(4)]
    orientation = rng.uniform(0, math.tau)
    cos_a, sin_a = math.cos(orientation), math.sin(orientation)
    hills = [(14, -18, 47, 42, rng.randint(32, 39)), (32, -3, 35, 41, 22),
             (-34, -46, 29, 27, rng.randint(10, 16)), (48, 40, 30, 25, 9)]
    forests = [(-37, 29, rng.randint(18, 30)), (28, 46, rng.randint(15, 24)),
               (-49, -28, rng.randint(16, 24))]
    lake_x, lake_z = rng.randint(-46, -36), rng.randint(-2, 7)
    lake_rx, lake_rz = rng.randint(9, 14), rng.randint(6, 10)
    heights, biomes, mask = [], [], []
    for z in range(depth):
        h_row, b_row, w_row = [], [], []
        for x in range(width):
            dx, dz = x - cx, z - cz
            theta = math.atan2(dz / rz, dx / rx)
            rim = (1 + .13 * math.sin(3 * theta + phases[0]) + .07 * math.cos(5 * theta + phases[1])
                   + .035 * math.sin(8 * theta + phases[2]) + .022 * math.cos(11 * theta + phases[3]))
            inland = (min(rim, 1.20) - math.hypot(dx / rx, dz / rz)) * min(rx, rz)
            u, v = dx * cos_a + dz * sin_a, -dx * sin_a + dz * cos_a
            lake = ((u - lake_x) / lake_rx) ** 2 + ((v - lake_z) / lake_rz) ** 2 < 1
            if inland <= 0 or lake:
                level, biome = 62, "ocean" if inland <= 0 else "lake"
            else:
                relief = sum(amp * max(0, 1 - ((u - a) / w) ** 2 - ((v - b) / d) ** 2) ** 2
                             for a, b, w, d, amp in hills)
                level = 63 + round(min(inland / 7, 2) + relief * min(1, inland / 12))
                wooded = any((u - a) ** 2 + (v - b) ** 2 < r * r for a, b, r in forests)
                biome = "stony_peaks" if level >= 91 else "forest" if wooded else "plains"
            h_row.append(level)
            b_row.append(biome)
            w_row.append(inland <= 0 or lake)
        heights.append(h_row)
        biomes.append(b_row)
        mask.append(w_row)
    return {"heightmap": heights, "biome_map": biomes, "water_mask": mask}


def street_pixels(terrain, layout):
    """Draw the exact road widths and plot footprints into a standalone RGB PNG."""
    heights, biomes = terrain["heightmap"], terrain["biome_map"]
    wet = terrain.get("water_mask")
    grid = layout.get("region_map")
    mountains = {r["id"] for r in layout.get("regions", ()) if r["terrain"] == "mountain"}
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
            if grid and grid[z][x] in mountains:
                base = AREA_COLORS["mountain"]
            shade = 4 * (row[max(0, x - 1)] - level) + 7 * (heights[max(0, z - 1)][x] - level)
            shade = max(-35, min(28, shade))
            colors.append(tuple(channel + shade for channel in base))
        pixels.append(colors)

    def paint(polygon, fill, outline=True):
        (left, top), _, (right, bottom), _ = polygon
        for z in range(top, bottom):
            for x in range(left, right):
                border = x in (left, right - 1) or z in (top, bottom - 1)
                pixels[z][x] = tuple((2 * a + b) // 3 for a, b in zip(fill, pixels[z][x])) if outline and border else fill

    for space in layout.get("public_spaces", []):
        paint(space["polygon"], (144, 221, 113) if space["type"] == "village_green" else (255, 229, 154))
    farm_colors = {"meadow": (126, 202, 189), "pasture": (73, 128, 98), "pen": (196, 158, 114)}
    for plot in layout["plots"]:
        cap = plot.get("building_limits", {}).get("max_floors")
        fill = LOT_COLORS.get(cap, (172, 190, 145))
        if layout.get("postwar"):
            fill = farm_colors.get(plot["type"], fill)
        paint(plot["polygon"], fill)
        if "croft" in plot:
            paint(plot["croft"], (184, 209, 121))
        if "headland" in plot:
            paint(plot["headland"], (201, 128, 52), False)
            for i, strip in enumerate(plot["strips"]):
                paint(strip, (255, 219, 134) if i % 2 else (239, 180, 66), False)

    inks = {"footpath": (247, 192, 63), "waterfront_path": (247, 192, 63), "side_street": (224, 203, 166),
            "local_link": (224, 203, 166), "collector_street": (207, 128, 85),
            "main_street": (255, 242, 207), "bridge": (208, 166, 213),
            "mountain_road": (207, 128, 85), "mountain_trail": (158, 42, 93)}
    lane_inks = {"green_lane": (36, 117, 62), "court_lane": (128, 81, 41),
                 "pasture": (131, 57, 85), "back_lane": (86, 64, 160)}
    for kind, color in inks.items():
        for street in layout["roads"]:
            if street["type"] == kind:
                ink = lane_inks.get(street.get("purpose"), color)
                for point in street["centerline"]:
                    for x, z in footprint(point, street["width"]):
                        pixels[z][x] = ink

    return pixels


def write_preview(path, terrain, layout):
    pixels = street_pixels(terrain, layout)
    scale = max(1, min(8, 1024 // max(len(pixels), len(pixels[0]))))
    path.write_bytes(png_bytes(pixels, scale))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("terrain", nargs="?", type=Path)
    parser.add_argument("--demo", choices=("river", "flat", "valley"), nargs="?", const="river",
                        help="Use a built-in river, flat city or highland valley.")
    parser.add_argument("--random-map", action="store_true", help="Generate a 256 by 256 island surrounded by sea.")
    parser.add_argument("--seed", type=int, help="Reproduce a --random-map terrain by seed.")
    parser.add_argument("--postwar", action="store_true",
                        help="Place a farming village and a citadel with one guarded grain road.")
    parser.add_argument("--prepare", action="store_true",
                        help="With --postwar, plan small flat building pads and selective tree clearing.")
    parser.add_argument("--site-map", type=Path, metavar="SITES.html",
                        help="Explore postwar plots, roads and terrain suitability maps offline.")
    parser.add_argument("--bridge", action="store_true", help="Plan a bridge if a suitable crossing exists.")
    parser.add_argument("--route", nargs=4, type=int, metavar=("X1", "Z1", "X2", "Z2"),
                        help="Survey a three-wide road between two local points and show it on the stage map.")
    parser.add_argument("--shortcut-budget", type=int, metavar="BLOCKS",
                        help="Maximum extra regional centerline steps for shortcuts. Zero uses only the backbone.")
    parser.add_argument("--coverage", type=int, choices=range(1, 101), metavar="1-100",
                        default=None, help="Target percent of connected road-suitable land "
                        "within 12 walking blocks of a street (default: 85).")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--save-terrain", type=Path, metavar="TERRAIN.json",
                        help="Save the generated island or demo input for use with later stages.")
    parser.add_argument("--preview", type=Path, metavar="MAP.png",
                        help="Also write a top-down PNG you can open directly.")
    parser.add_argument("--stage-maps", type=Path, metavar="PLAN.svg",
                        help="Draw terrain regions, selected routes, and finished streets side by side.")
    parser.add_argument("--road-map", type=Path, metavar="ROADS.html",
                        help="Write an offline interactive map of every road and path, with elevation profiles.")
    args = parser.parse_args()
    if args.prepare and not args.postwar:
        parser.error("Use --prepare together with --postwar.")
    if args.postwar and (args.bridge or args.route or args.shortcut_budget is not None or args.coverage):
        parser.error("--postwar chooses one overland route. Omit --bridge, --route, --shortcut-budget and --coverage.")
    if args.site_map:
        outputs = (args.terrain, args.output, args.preview, args.road_map, args.stage_maps, args.save_terrain)
        if not args.postwar or args.site_map.suffix.lower() != ".html" or any(
                p and p.resolve() == args.site_map.resolve() for p in outputs):
            parser.error("Use --postwar and a separate .html file for --site-map.")
    if args.road_map:
        other_files = (args.terrain, args.output, args.save_terrain, args.stage_maps, args.preview)
        if args.road_map.suffix.lower() != ".html" or any(
                p and p.resolve() == args.road_map.resolve() for p in other_files):
            parser.error("Use a separate .html file for --road-map.")
    if args.shortcut_budget is not None and args.shortcut_budget < 0:
        parser.error("--shortcut-budget must be nonnegative.")
    if args.stage_maps and (args.stage_maps.suffix.lower() != ".svg"
                            or args.stage_maps.resolve() == args.output.resolve()):
        parser.error("Use a separate .svg file for --stage-maps.")
    if args.preview and (args.preview.suffix.lower() != ".png"
                         or args.preview.resolve() == args.output.resolve()):
        parser.error("Use a separate .png file for --preview.")
    if sum((args.terrain is not None, bool(args.demo), args.random_map)) != 1:
        parser.error("Choose one terrain file, --demo, or --random-map.")
    if args.seed is not None and not args.random_map:
        parser.error("--seed applies to --random-map.")
    if args.save_terrain:
        others = (args.output, args.preview, args.stage_maps)
        if args.terrain or args.save_terrain.suffix.lower() != ".json" or any(
                p and p.resolve() == args.save_terrain.resolve() for p in others):
            parser.error("--save-terrain needs a separate .json path and a generated map.")
    if args.random_map:
        seed = args.seed if args.seed is not None else random.SystemRandom().randrange(2**32)
        terrain = random_terrain(seed)
        terrain["terrain_seed"] = seed
        print(f"Random terrain seed {seed}.")
    elif args.demo:
        terrain = demo_terrain(args.demo)
    else:
        opener = gzip.open if args.terrain.suffix.lower() == ".gz" else open
        with opener(args.terrain, "rt", encoding="utf-8") as source:
            terrain = json.load(source)
    if args.prepare and not args.terrain:
        from gdmc_site_work import demo_trees
        terrain["tree_mask"] = demo_trees(terrain, terrain.get("terrain_seed", 42))
    scores = {} if args.site_map else None
    layout = plan_layout(
        terrain["heightmap"], terrain["biome_map"], terrain.get("water_mask"),
        postwar=args.postwar, blocked_mask=terrain.get("blocked_mask") if args.postwar else None,
        prepare=args.prepare, tree_mask=terrain.get("tree_mask") if args.prepare else None,
        score_maps=scores, allow_bridge=args.bridge, coverage_target=args.coverage or DEFAULT_COVERAGE,
        shortcut_budget=args.shortcut_budget,
        route_between=(args.route[:2], args.route[2:]) if args.route else None,
    )
    for key in ("terrain_seed", "origin_xz"):
        if key in terrain:
            layout[key] = terrain[key]
    if args.save_terrain:
        args.save_terrain.write_text(json.dumps(terrain, separators=(",", ":")) + "\n", encoding="utf-8")
    args.output.write_text(json.dumps(layout, indent=2) + "\n")
    if args.preview:
        write_preview(args.preview, terrain, layout)
    if args.stage_maps:
        write_stage_maps(args.stage_maps, terrain, layout, street_pixels(terrain, layout))
    if args.road_map:
        from gdmc_road_map import write_road_map
        write_road_map(args.road_map, terrain, layout)
    if args.site_map:
        from gdmc_site_map import write_site_map
        write_site_map(args.site_map, terrain, layout, scores)
    if args.postwar:
        plan = layout["postwar"]
        if plan["status"] != "planned":
            print("No postwar layout:", plan["reason"])
            return
        print(f"Village {plan['village']} to citadel {plan['citadel']}: {plan['grain_road_steps']} steps. "
              f"One guarded crossing verified. {len(layout['plots'])} plots, {len(layout['roads'])} roads and paths.")
        if args.prepare:
            work = layout["site_work"]
            print(f"Site work: {len(work['trees'])} trees, {work['cut_blocks']} blocks cut, "
                  f"{work['fill_blocks']} blocks filled.")
        if plan["omitted"]:
            print("No suitable site for:", ", ".join(plan["omitted"]))
        return
    reachable = sum(r["junction_reachable"] for r in layout["regions"])
    print(f"Terrain areas {len(layout['regions'])}, reachable junctions {reachable}, "
          f"regional connections {len(layout['region_connections'])}.")
    print(f"Generated {len(layout['roads'])} roads and {len(layout['plots'])} plots.")
    benches = layout["mountain_sites"]
    if layout["mountain_benches_surveyed"]:
        road_sites = sum(site["access_mode"] == "road" for site in benches)
        print(f"Mountain benches: {layout['mountain_benches_surveyed']} surveyed, "
              f"{road_sites} connected by road and {len(benches)-road_sites} by trail.")
    network = layout["regional_metrics"]
    if network["junction_pairs"]:
        print(f"Mean regional trip {network['mean_trip_blocks']} blocks, "
              f"terrain cost {network['mean_trip_cost']} "
              f"({network['backbone_mean_trip_cost']} on the backbone).")
    if args.route:
        alignment = layout["requested_road"]
        if alignment["status"] == "found":
            profile = alignment["elevation"]
            print(f"Requested road covers {alignment['length_blocks']} blocks at cost {alignment['cost']}, "
                  f"with {profile['ascent_blocks']} up and {profile['descent_blocks']} down.")
            if profile["grade_window_steps"]:
                change = profile["max_window_rise_blocks"]
                print(f"Largest elevation change over {profile['grade_window_steps']} steps "
                      f"is {change} block{'s' if change != 1 else ''}.")
        elif alignment["status"] == "unsuitable_endpoint":
            print(f"Requested road: no clear three-block footprint at {', '.join(alignment['blocked_endpoints'])}.")
        else:
            print("Requested road: the two endpoints have no connected vehicle corridor.")
    coverage = layout["coverage"]
    print(f"Street coverage {coverage['served_percent']}% "
          f"({coverage['served_cells']}/{coverage['connected_suitable_cells']} suitable cells, "
          f"target {coverage['target_percent']}%).")
    print(f"Within the same walking distance of a street: {coverage['served_dry_land_percent']}% of all dry land.")


if __name__ == "__main__":
    main()
