"""Elevation costs and shortest routes on the horizontal Minecraft block grid."""
import heapq
from math import inf

DIRECTIONS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def distance(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def neighbors(point):
    x, z = point
    return ((x + dx, z + dz) for dx, dz in DIRECTIONS)


def edge_key(a, b):
    return (a, b) if a < b else (b, a)


def survey_edges(land, height):
    """Price each traversable edge in both directions using only measured differences in Y."""
    roads, paths = {}, {}
    for x, z in land:
        p = (x, z)
        for dx, dz in ((1, 0), (0, 1)):
            q = x + dx, z + dz
            if q not in land:
                continue
            rise = height(q) - height(p)
            if abs(rise) > 1:
                continue
            # Count adjacent one-block rises on the same incline, up to two at either end.
            sustained = 0
            if rise:
                for start, direction in ((p, -1), (q, 1)):
                    prev = start
                    for _ in range(2):
                        other = prev[0] + direction * dx, prev[1] + direction * dz
                        if other not in land or height(other) - height(prev) != direction * rise:
                            break
                        sustained += 1
                        prev = other
            # A three-wide road needs more work on a bank sloping across its width.
            crossfall = 0
            for i, j in (p, q):
                left, right = (i - dz, j + dx), (i + dz, j - dx)
                if left in land and right in land:
                    crossfall = max(crossfall, abs(height(left) - height(right)))
            roads[p, q] = 1 + 6 * abs(rise) + 4 * sustained + 2 * max(0, crossfall - 1)
            paths[p, q] = 1 + 3 * abs(rise) + sustained
    return roads, paths


def with_site_costs(edges, penalties):
    """Add two-sided construction costs while retaining equal costs in either direction."""
    if not penalties:
        return edges
    return {(a, b): cost + (penalties.get(a, 0) + penalties.get(b, 0) + 1) // 2
            for (a, b), cost in edges.items()}


def path_cost(path, weights):
    return sum(weights[edge_key(a, b)] for a, b in zip(path, path[1:]))


def cost_field(sources, allowed, weights, *, blocked=(), targets=None, region_at=None):
    """Cheapest cost and predecessor from any source, optionally staying inside each district."""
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
            if q not in allowed or q in blocked or (region_at and region_at(q) != region_at(p)):
                continue
            trial = cost + weights.get(edge_key(p, q), inf)
            if trial < costs.get(q, inf):
                costs[q], parents[q] = trial, p
                heapq.heappush(queue, (trial, q))
    return costs, parents, None


def trace(parents, end):
    path = []
    while end is not None:
        path.append(end)
        end = parents[end]
    return path[::-1]


def route(start, goal, allowed, height, penalties=None, *, weights=None, turn_cost=0, grade_cost=0):
    """A* minimizes total edge cost, then prefers fewer bends among equally good routes."""
    if start not in allowed or goal not in allowed:
        return [], 0
    if weights is None:
        roads, _ = survey_edges(allowed, height)
        weights = with_site_costs(roads, penalties)
    remaining = distance(start, goal)
    queue = [(remaining, 0, remaining, 0, start, -1)]
    costs = {(start, -1): (0, 0)}
    previous = {}
    while queue:
        _, bends, _, cost, p, heading = heapq.heappop(queue)
        state = (p, heading)
        if (cost, bends) != costs[state]:
            continue
        if p == goal:
            path = [p]
            while state in previous:
                state = previous[state]
                path.append(state[0])
            return path[::-1], cost
        for direction, q in enumerate(neighbors(p)):
            if q not in allowed:
                continue
            step = weights.get(edge_key(p, q))
            if step is None:
                continue
            turning = int(heading != -1 and heading != direction)
            trial = cost + step + turn_cost*turning
            if grade_cost and height(p) != height(q):
                # Repeated steps are hard on a loaded cart, even at low altitude.
                dx, dz = DIRECTIONS[direction]
                previous_point = p[0]-dx, p[1]-dz
                if heading == direction and height(p)-height(previous_point) == height(q)-height(p):
                    trial += grade_cost
            turns = bends + turning
            other = q, direction
            if (trial, turns) < costs.get(other, (inf, inf)):
                costs[other] = trial, turns
                previous[other] = state
                remaining = distance(q, goal)
                heapq.heappush(queue, (trial + remaining, turns, remaining, trial, q, direction))
    return [], 0


def elevation_profile(path, height):
    levels = [height(p) for p in path]
    changes = [b - a for a, b in zip(levels, levels[1:])]
    span = min(4, len(changes))
    return {"surface_y": levels, "ascent_blocks": sum(d for d in changes if d > 0),
            "descent_blocks": -sum(d for d in changes if d < 0), "grade_window_steps": span,
            "max_window_rise_blocks": max((abs(b - a) for a, b in zip(levels, levels[span:])), default=0)}
