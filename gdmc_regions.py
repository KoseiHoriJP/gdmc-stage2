"""Terrain regions, their road junctions, and the crossings between them."""
import heapq
from collections import Counter, defaultdict, deque
from math import ceil

DIRECTIONS = ((1, 0), (-1, 0), (0, 1), (0, -1))
TERRAIN_NAMES = {"plain": "Plains", "woodland": "Woodland", "hills": "Hills",
                 "mountain": "Mountains", "waterfront": "Waterfront"}
WOODED_BIOMES = ("forest", "taiga", "jungle", "grove")
MOUNTAIN_BIOMES = ("mountain", "peak", "snowy_slopes")


def area(x, z, width, depth):
    return {(i, j) for i in range(x, x + width) for j in range(z, z + depth)}


def distance(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def neighbors(point):
    x, z = point
    return ((x + dx, z + dz) for dx, dz in DIRECTIONS)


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


def terrain_patches(land, kinds, height):
    """Collect contiguous terrain of the same kind without stepping over a cliff."""
    remaining = set(land)
    for start in sorted(land, key=lambda p: (p[1], p[0])):
        if start not in remaining:
            continue
        kind = kinds[start]
        remaining.remove(start)
        patch = {start}
        queue = deque([start])
        while queue:
            p = queue.popleft()
            for q in neighbors(p):
                if q in remaining and kinds[q] == kind and abs(height(p) - height(q)) <= 2:
                    remaining.remove(q)
                    patch.add(q)
                    queue.append(q)
        yield kind, patch


def central_cell(cells):
    cx = sum(x for x, _ in cells) / len(cells)
    cz = sum(z for _, z in cells) / len(cells)
    return min(cells, key=lambda p: ((p[0] - cx) ** 2 + (p[1] - cz) ** 2, p))


def split_patch(patch, height):
    """Split a very large uniform tract into contiguous neighborhoods by walking distance."""
    width = max(x for x, _ in patch) - min(x for x, _ in patch) + 1
    depth = max(z for _, z in patch) - min(z for _, z in patch) + 1
    count = max(ceil(len(patch) / 6500), ceil(max(width, depth) / 145))
    if count == 1:
        return [patch]

    steps, owners = {}, {}
    seed = central_cell(patch)
    for owner in range(count):
        if owner:
            seed = max(steps, key=lambda p: (steps[p], p))
        steps[seed], owners[seed] = 0, owner
        queue = deque([seed])
        while queue:
            p = queue.popleft()
            cost = steps[p] + 1
            for q in neighbors(p):
                if (q in patch and abs(height(q) - height(p)) <= 2
                        and cost < steps.get(q, float("inf"))):
                    steps[q], owners[q] = cost, owner
                    queue.append(q)
    parts = [set() for _ in range(count)]
    for p, owner in owners.items():
        parts[owner].add(p)
    return parts


def identify_sea(rows, cols, water, biome):
    """Trace ocean water inland from the map frame, stopping at named fresh water."""
    frame = {(x, z) for x in range(cols) for z in (0, rows - 1)}
    frame.update((x, z) for x in (0, cols - 1) for z in range(rows))
    wet_frame = frame & water
    ocean_frame = {p for p in wet_frame if "ocean" in biome(p)}

    def freshwater(p):
        name = biome(p)
        return any(word in name for word in ("lake", "river", "pond"))

    # With a mask and no biome labels, a closed wet frame is evidence of open sea.
    sea = {p for p in wet_frame if not freshwater(p)} if frame <= water else ocean_frame
    queue = deque(sorted(sea))
    while queue:
        for q in neighbors(queue.popleft()):
            if q in water and q not in sea and not freshwater(q):
                sea.add(q)
                queue.append(q)
    return sea, frame <= sea and len(water) < rows * cols


def reference_elevation(land, sea, height):
    """Use the sea surface or the map's lowlands as the reference for local elevation."""
    if sea:
        elevations = sorted(height(p) for p in sea)
        return elevations[len(elevations) // 2]
    elevations = sorted(height(p) for p in land)
    return elevations[len(elevations) // 10] if elevations else None


def survey_terrain(land, height, biome, shore_distance, sea, *, baseline=None):
    """Survey unmerged terrain at each dry cell, including its surrounding relief."""
    if baseline is None:
        baseline = reference_elevation(land, sea, height)
    kinds, relief = {}, {}
    for x, z in land:
        p = (x, z)
        levels = [height(p)]
        for dz in (-6, 0, 6):
            for dx in (-6, 0, 6):
                q = (x + dx, z + dz)
                if q in land:
                    levels.append(height(q))
        relief[p] = max(levels) - min(levels)
        name = biome(p)
        if (height(p) - baseline >= 24 or relief[p] >= 18
                or any(word in name for word in MOUNTAIN_BIOMES)):
            kinds[p] = "mountain"
        elif relief[p] >= 6:
            kinds[p] = "hills"
        elif shore_distance.get(p, 9) <= 8:
            kinds[p] = "waterfront"
        elif any(word in name for word in WOODED_BIOMES):
            kinds[p] = "woodland"
        else:
            kinds[p] = "plain"
    return kinds, relief


def map_regions(rows, cols, land, height, kinds, road_cells, home):
    """Label all dry cells before considering any roads. Water has the reserved ID zero."""

    owners, areas = {}, []
    def register(cells, kind):
        number = len(areas) + 1
        areas.append({"id": number, "terrain": kind, "name": f"{TERRAIN_NAMES[kind]} {number}",
                      "junction": None, "status": "no_junction", "junction_reachable": False})
        owners.update(dict.fromkeys(cells, number))

    minimum = max(16, min(180, len(land) // 100))
    for kind, patch in terrain_patches(land, kinds, height):
        if len(patch) >= minimum:
            for part in split_patch(patch, height):
                register(part, kind)

    # Absorb small speckles into the closest established area, respecting water and cliffs.
    remaining = land - owners.keys()
    fringe = {q for p in remaining for q in neighbors(p) if q in owners}
    queue = deque(sorted(fringe, key=lambda p: (owners[p], p)))
    while queue:
        p = queue.popleft()
        for q in neighbors(p):
            if q in remaining and abs(height(p) - height(q)) <= 2:
                remaining.remove(q)
                owners[q] = owners[p]
                queue.append(q)
    for start in sorted(remaining):
        if start not in remaining:
            continue
        island = {start}
        remaining.remove(start)
        queue = deque([start])
        while queue:
            p = queue.popleft()
            for q in neighbors(p):
                if q in remaining and abs(height(p) - height(q)) <= 2:
                    remaining.remove(q)
                    island.add(q)
                    queue.append(q)
        counts = Counter(kinds[p] for p in island)
        register(island, min(counts, key=lambda k: (-counts[k], k)))

    grid = [[0] * cols for _ in range(rows)]
    usable = defaultdict(set)
    counts = Counter(owners.values())
    for (x, z), number in owners.items():
        grid[z][x] = number
        if (x, z) in road_cells:
            usable[number].add((x, z))

    territories = {}
    for area in areas:
        number = area["id"]
        area["cells"] = counts[number]
        remaining = usable[number]
        best = set()
        best_key = (False, 0)
        for p in sorted(remaining):
            if p in remaining:
                component = set(walk_distances(p, remaining, height))
                remaining.difference_update(component)
                key = (p in home, len(component))
                if key > best_key:
                    best_key, best = key, component
        if best:
            territories[number] = best
            area["junction"] = central_cell(best)
            area["status"] = "unconnected"
    return grid, areas, territories


def gateway_candidates(territories, hubs, height, penalties):
    """Find the cheapest walkable boundary crossing for each neighboring pair."""
    owner = {p: i for i, cells in territories.items() for p in cells}
    costs = {}
    for number, cells in territories.items():
        hub = hubs[number]
        costs[hub] = 0
        queue = [(0, hub)]
        while queue:
            cost, p = heapq.heappop(queue)
            if cost != costs[p]:
                continue
            for q in neighbors(p):
                if q not in cells:
                    continue
                rise = abs(height(p) - height(q))
                trial = cost + 1 + 6 * rise + penalties.get(q, 0)
                if rise <= 1 and trial < costs.get(q, float("inf")):
                    costs[q] = trial
                    heapq.heappush(queue, (trial, q))

    best = {}
    for (x, z), a in owner.items():
        p = (x, z)
        for q in ((x + 1, z), (x, z + 1)):
            b = owner.get(q)
            if b is None or a == b or abs(height(p) - height(q)) > 1:
                continue
            i, j, left, right = (a, b, p, q) if a < b else (b, a, q, p)
            cost = costs[p] + costs[q] + 1 + 6 * abs(height(p) - height(q))
            candidate = (cost, i, j, left, right)
            if (i, j) not in best or candidate < best[i, j]:
                best[i, j] = candidate
    return sorted(best.values()), costs, owner


def land_links(root, candidates):
    """Span the region component using the cheapest available boundary crossings."""
    group = {root}
    selected = []
    while True:
        edge = next((e for e in candidates if (e[1] in group) != (e[2] in group)), None)
        if edge is None:
            break
        group.update(edge[1:3])
        selected.append((edge, "backbone"))
    return group, selected


def centerline_edges(links):
    edges = set()
    for link in links:
        points = [tuple(p) for p in link["centerline"]]
        edges.update(tuple(sorted((a, b))) for a, b in zip(points, points[1:]))
    return edges


def trip_lengths(edges, hubs):
    """Exact shortest horizontal trips on shared pavement, counting each hub pair once."""
    hubs = [tuple(p) for p in hubs]
    adjacent = defaultdict(list)
    for a, b in edges:
        adjacent[a].append(b)
        adjacent[b].append(a)
    nodes = set(hubs) | {p for p in adjacent if len(adjacent[p]) != 2}
    graph = defaultdict(list)
    for start in nodes:
        for p in adjacent[start]:
            previous, steps = start, 1
            while p not in nodes:
                a, b = adjacent[p]
                previous, p = p, b if a == previous else a
                steps += 1
            if p != start:
                graph[start].append((p, steps))

    trips = []
    for i, start in enumerate(hubs):
        lengths = {start: 0}
        queue = [(0, start)]
        while queue:
            length, p = heapq.heappop(queue)
            if length != lengths[p]:
                continue
            for q, steps in graph[p]:
                new = length + steps
                if new < lengths.get(q, float("inf")):
                    lengths[q] = new
                    heapq.heappush(queue, (new, q))
        trips.extend(lengths[q] for q in hubs[i + 1:])
    return trips


def regional_metrics(links, hubs):
    base = centerline_edges(link for link in links if link["role"] == "backbone")
    final = centerline_edges(links)
    before, after = trip_lengths(base, hubs), trip_lengths(final, hubs)
    return {"road_junctions": len(hubs), "junction_pairs": len(after),
            "backbone_steps": len(base), "built_steps": len(final),
            "backbone_mean_trip_blocks": round(sum(before) / max(1, len(before)), 1),
            "mean_trip_blocks": round(sum(after) / max(1, len(after)), 1),
            "longest_trip_blocks": max(after, default=0)}


def choose_shortcuts(links, alternatives, hubs, height, penalties, budget=None):
    """Spend the loop budget on the most trip distance saved per unit of new construction."""
    built = centerline_edges(links)
    options = [(link, centerline_edges([link])) for link in alternatives]
    total = sum(trip_lengths(built, hubs))
    for _ in range(max(1, len(hubs) // 5)):
        best, best_score = None, None
        for link, edges in options:
            added = edges - built
            if not added or (budget is not None and len(added) > budget):
                continue
            cost = sum(1 + 6 * abs(height(a) - height(b))
                       + (penalties.get(a, 0) + penalties.get(b, 0)) // 2 for a, b in added)
            saved = total - sum(trip_lengths(built | added, hubs))
            if saved < max(8, cost):
                continue
            score = (saved / cost, saved, -len(added))
            if best_score is None or score > best_score:
                best_score = score
                best = link, added, cost, saved
        if best is None:
            break
        link, added, cost, saved = best
        link.update(added_steps=len(added), construction_cost=cost, trip_blocks_saved=saved)
        links.append(link)
        total -= saved
        built.update(added)
        if budget is not None:
            budget -= len(added)
        options = [(other, edges) for other, edges in options if other is not link]


def regional_network(areas, territories, home, height, penalties, crossings, bridge_sites, footprint,
                     shortcut_budget=None):
    """Select the region graph, then trace its edges from junction to gateway with A*."""
    hubs = {a["id"]: a["junction"] for a in areas if a["junction"] is not None}
    candidates, costs, owner = gateway_candidates(territories, hubs, height, penalties)
    home_ids = [i for i, hub in hubs.items() if hub in home]
    if not home_ids:
        return None, set(), [], []
    root = min(home_ids, key=lambda i: (-len(territories[i]), i))
    active, chosen = land_links(root, candidates)

    def trace(edges):
        result = []
        for (_, a, b, left, right), role in edges:
            leg_a, _ = route(hubs[a], left, territories[a], height, penalties)
            leg_b, _ = route(right, hubs[b], territories[b], height, penalties)
            result.append({"regions": [a, b], "kind": "land", "role": role,
                           "gateways": [left, right], "centerline": leg_a + leg_b})
        return result

    links = trace(chosen)
    ranked = []
    for deck, cells, deck_y, span in crossings:
        left, right = deck[0], deck[-1]
        a, b = owner.get(left), owner.get(right)
        if a in active and b is not None and b not in active and len(territories[b]) >= 60:
            ranked.append((costs[left] + costs[right] + 4 * span, left, right,
                           a, b, deck, cells, deck_y, span))

    sites = []
    far_networks = {}
    for _, left, right, a, b, deck, cells, deck_y, span in sorted(ranked, key=lambda c: c[:3]):
        far_leg, _ = route(right, hubs[b], territories[b], height, penalties)
        if len(far_leg) < 7:
            continue
        if b not in far_networks:
            far_ids, far_edges = land_links(b, candidates)
            far_links = trace(far_edges)
            # Reserve every future far-bank arterial before promising plots on the approach.
            reserved = {q for link in far_links for p in link["centerline"] for q in footprint(p, 5)}
            details = far_ids, far_links, reserved
            far_networks.update(dict.fromkeys(far_ids, details))
        far_ids, far_links, reserved = far_networks[b]
        sites = bridge_sites(far_leg, reserved | cells)[:2]
        if len(sites) < 2:
            sites = []
            continue
        near_leg, _ = route(hubs[a], left, territories[a], height, penalties)
        links.append({"regions": [a, b], "kind": "bridge", "role": "backbone",
                      "gateways": [left, right], "deck": deck, "deck_y": deck_y, "water_span": span,
                      "centerline": near_leg[:-1] + deck + far_leg[1:]})
        active.update(far_ids)
        links.extend(far_links)
        break

    existing = {tuple(link["regions"]) for link in links if link["kind"] == "land"}
    alternatives = []
    if shortcut_budget != 0:
        alternatives = trace([(e, "shortcut") for e in candidates
                              if e[1] in active and e[2] in active and e[1:3] not in existing])
    # Earlier bridge decisions have already guaranteed these far-bank lots.
    if sites:
        reserved = {q for (cells, _, _), _ in sites for p in cells for q in footprint(p, 5)}
        alternatives = [link for link in alternatives if reserved.isdisjoint(link["centerline"])]
    choose_shortcuts(links, alternatives, [hubs[i] for i in sorted(active)], height, penalties, shortcut_budget)

    for area in areas:
        if area["id"] in active:
            area["status"] = "connected"
    for i, link in enumerate(links, 1):
        link["id"] = i
    return root, active, links, sites
