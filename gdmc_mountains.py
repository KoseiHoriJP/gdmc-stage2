"""Survey natural mountain benches and connect a usable lot on each reachable bench."""
import heapq
from typing import NamedTuple

from gdmc_regions import area, neighbors


class BenchPad(NamedTuple):
    x: int
    z: int
    width: int
    depth: int
    low: int
    high: int


def survey_benches(land, mountain, height):
    """Group adjoining feasible placements into terraces. Each pad has a dry one-cell apron."""
    anchors = {}
    for x, z in mountain:
        for width, depth in ((5, 6), (6, 5)):
            far = x + width - 1, z + depth - 1
            if far not in mountain or abs(height(far) - height((x, z))) > 1:
                continue
            pad = area(x, z, width, depth)
            if not pad <= mountain:
                continue
            levels = [height(p) for p in pad]
            low, high = min(levels), max(levels)
            if high - low > 1:
                continue
            apron = area(x - 1, z - 1, width + 2, depth + 2)
            if apron <= land:
                heights = [height(p) for p in apron]
                if max(heights) - min(heights) <= 2:
                    anchors.setdefault((x, z), []).append(BenchPad(x, z, width, depth, low, high))

    groups = []
    for start in sorted(anchors):
        if start not in anchors:
            continue
        stack, group = [(start, anchors.pop(start))], []
        while stack:
            p, pads = stack.pop()
            group.extend(pads)
            for q in neighbors(p):
                if q in anchors:
                    stack.append((q, anchors.pop(q)))
        groups.append(group)
    return groups


def scarce_bench_space(groups):
    """Set aside one lot where all possible placements overlap, including clearance for roads."""
    guarded = set()
    for group in groups:
        left, top = max(p.x for p in group), max(p.z for p in group)
        right = min(p.x + p.width for p in group)
        bottom = min(p.z + p.depth for p in group)
        if left < right and top < bottom:
            x, z, w, d, _, _ = min(group, key=lambda p: (p.high - p.low, p))
            guarded.update(area(x - 1, z - 1, w + 2, d + 2))
    return guarded


def access_distances(sources, allowed, height, penalties, *, blocked=(), targets=None):
    """Multi-source terrain-weighted Dijkstra, optionally stopping at the first frontage."""
    costs = {p: 0 for p in sources if p in allowed and p not in blocked}
    parents = dict.fromkeys(costs)
    queue = [(0, p) for p in costs]
    heapq.heapify(queue)
    while queue:
        cost, p = heapq.heappop(queue)
        if cost != costs[p]:
            continue
        if targets is not None and p in targets:
            return costs, parents, p
        for q in neighbors(p):
            if q not in allowed or q in blocked:
                continue
            rise = abs(height(q) - height(p))
            if rise > 1:
                continue
            trial = cost + 1 + 6 * rise + penalties.get(q, 0)
            if trial < costs.get(q, float("inf")):
                costs[q] = trial
                parents[q] = p
                heapq.heappush(queue, (trial, q))
    return costs, parents, None


def frontages(pad, radius, height, costs):
    """A pedestrian arrives next to the doorway. A road arrives one half-width farther out."""
    x, z, w, d, _, _ = pad
    sides = [(i, j, 0, dz) for i in range(x, x + w) for j, dz in ((z, -1), (z + d - 1, 1))]
    sides.extend((i, j, dx, 0) for j in range(z, z + d) for i, dx in ((x, -1), (x + w - 1, 1)))
    goals = {}
    for i, j, dx, dz in sides:
        end = i + (radius + 1) * dx, j + (radius + 1) * dz
        door, access = (i, j), (i + dx, j + dz)
        if end in costs and abs(height(door) - height(access)) <= 1:
            goals[end] = door, access
    return goals


def trace(parents, end):
    path = []
    while end is not None:
        path.append(end)
        end = parents[end]
    return path[::-1]


def best_approach(pads, mode, field, height):
    sources, allowed, penalties, costs, parents = field
    radius = int(mode == "road")
    ranked = []
    for pad in pads:
        goals = frontages(pad, radius, height, costs)
        if goals:
            ranked.append((min(costs[p] for p in goals), pad.high - pad.low, pad))
    best = None
    for lower_bound, _, pad in sorted(ranked):
        if best and lower_bound >= best[0]:
            break
        x, z, w, d, _, _ = pad
        blocked = area(x - radius, z - radius, w + 2 * radius, d + 2 * radius)
        goals = frontages(pad, radius, height, costs)
        end = min(goals, key=lambda p: (costs[p], p))
        path = trace(parents, end)
        cost = costs[end]
        if not blocked.isdisjoint(path):
            # A shortest path on the open ground may cut through its own future building.
            local_cost, local_parents, end = access_distances(
                sources, allowed, height, penalties, blocked=blocked, targets=goals)
            if end is None:
                continue
            path, cost = trace(local_parents, end), local_cost[end]
        if best is None or cost < best[0]:
            door, access = goals[end]
            best = cost, pad, door, access, path
    return best


def connect_benches(groups, land, road_cells, height, penalties, relief, roads, occupied_roads, occupied_plots, footprint):
    """Yield actual sites in turn so each subsequent connection can reuse newly built routes."""
    fields = {}
    # Reuse reachability when several successive benches have no route to town.
    for group in groups:
        occupied = occupied_roads | occupied_plots
        pads = [pad for pad in group if area(*pad[:4]).isdisjoint(occupied)]
        if not pads:
            continue
        for mode in ("road", "trail"):
            if mode not in fields:
                if mode == "road":
                    blocked = {q for p in occupied_plots for q in footprint(p, 3)}
                    allowed = road_cells - blocked
                    sources = {p for road in roads if road["width"] > 1 for p in road["centerline"]}
                    terrain_cost = penalties
                else:
                    allowed = land - occupied_plots
                    sources = occupied_roads & allowed
                    terrain_cost = {p: relief[p] // 6 for p in allowed}
                costs, parents, _ = access_distances(sources, allowed, height, terrain_cost)
                fields[mode] = sources, allowed, terrain_cost, costs, parents
            approach = best_approach(pads, mode, fields[mode], height)
            if approach:
                _, pad, door, access, path = approach
                yield mode, pad, door, access, path
                fields.clear()
                break
