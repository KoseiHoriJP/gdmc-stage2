"""Fit inhabited frontages around a shared green. Nothing here stamps a fixed village."""
from gdmc_regions import area, walk_distances
from gdmc_routing import cost_field, distance, edge_key, trace
from gdmc_site_work import work_area

VILLAGE = "village"


def rectangle(a, b):
    x, z = min(a[0], b[0]), min(a[1], b[1])
    r, s = max(a[0], b[0])+1, max(a[1], b[1])+1
    return [(x, z), (r, z), (r, s), (x, s)]


def index(land, available):
    """Prefix sums for constant-time clearance tests in either lane orientation."""
    x0, z0 = map(min, zip(*land))
    x1, z1 = map(max, zip(*land))
    grid = [[0]*(x1-x0+2)]
    for z in range(z0, z1+1):
        row, total = [0], 0
        for x in range(x0, x1+1):
            total += (x, z) not in available
            row.append(grid[-1][x-x0+1] + total)
        grid.append(row)

    def clear(a, b):
        x, z = min(a[0], b[0])-x0, min(a[1], b[1])-z0
        u, v = max(a[0], b[0])+1-x0, max(a[1], b[1])+1-z0
        return (x >= 0 and z >= 0 and u <= x1-x0+1 and v <= z1-z0+1
                and grid[v][u]-grid[v][x] == grid[z][u]-grid[z][x])
    return clear


def usable(path, weights):
    return all(edge_key(a, b) in weights for a, b in zip(path, path[1:]))


def frame(start, along, across):
    x, z = start
    i, j = along
    a, b = across
    return lambda u, v: (x+u*i+v*a, z+u*j+v*b)


def candidate_frontages(n, costs, allowed):
    """Try parallel frontages first, then one short row where the bank narrows."""
    land = n.local[VILLAGE]
    available = land.intersection(n.s.scores["housing"]) - n.reserved - n.paved
    buildable, lane = index(land, available), index(land, allowed)
    # The ends of the proposed lane extend one cell beyond the house rows.
    # Scan both axes and choose the cheaper end to join the existing network.
    for sides, count in ((2, 4), (2, 3), (2, 2), (1, 3), (1, 2)):
        length = 5*count
        shortlist = []
        for along in ((1, 0), (0, 1)):
            for start in costs:
                x, z = start
                end = x+along[0]*(length+1), z+along[1]*(length+1)
                if end not in costs or not lane(start, end):
                    continue
                for sign in (-1, 1):
                    across = sign*along[1], sign*along[0]
                    pt = frame(start, along, across)
                    if not buildable(pt(1, -9), pt(length, -2)):
                        continue
                    if not buildable(pt(1, 2), pt(length, 14 if sides == 2 else 5)):
                        continue
                    # Endpoint cost estimates the spur length. Favor following a contour.
                    near = min(costs[start], costs[end])
                    rough = abs(n.s.height(start)-n.s.height(end))
                    rank = near + 5*rough + distance(pt(length//2, 3), n.start)//3
                    shortlist.append((rank, start, along, across))
        if shortlist:
            yield sides, count, sorted(shortlist)[:52]


def green_entries(survey, pt, length):
    """A retained tree on the green must not stand in the chosen entrance."""
    return [u for u in range(1, length+1) if pt(u, 2) not in survey.trees
            and abs(survey.height(pt(u, 1))-survey.height(pt(u, 2))) <= 1]


def evaluate(n, candidate, sides, count, parents, costs, foot):
    _, start, along, across = candidate
    pt = frame(start, along, across)
    length = 5*count
    lane = [pt(u, 0) for u in range(length+2)]
    if not usable(lane, n.s.weights):
        return
    green = {pt(u, v) for u in range(1, length+1) for v in range(2, 6)}
    levels = [n.s.height(p) for p in green]
    if max(levels)-min(levels) > 2 or len(green & n.s.trees) > count:
        return
    if not green_entries(n.s, pt, length):
        return
    # A narrow return walk gives the second row access without paving a second cart lane.
    walk = []
    if sides == 2:
        walk = ([pt(0, v) for v in range(7)] + [pt(u, 6) for u in range(1, length+2)]
                + [pt(length+1, v) for v in range(5, -1, -1)])
        if not set(walk) <= foot or not usable(walk, n.s.foot):
            return
    fit, occupied = [], green.copy()
    for v, sign, width in [(0, -1, 3), (6, 1, 1)][:sides]:
        direction = (sign*across[0], sign*across[1])
        for i in range(count):
            site = n.site("house", VILLAGE, pt(3+5*i, v), direction, width, (5, 8))
            if not site:
                return
            fit.append(site)
            occupied.update(site[1])
    # Approach the lane at a free entrance. Never cut through a future garden.
    approach = None
    for entry in sorted(lane, key=lambda p: (costs[p], p)):
        path = trace(parents, entry)
        if all(area(x-1, z-1, 3, 3).isdisjoint(occupied) for x, z in path):
            approach = path
            break
    if not approach:
        return
    drive = {q for x, z in lane+approach for q in area(x-1, z-1, 3, 3)}
    clearing = drive | set(walk)
    volume = 0
    for plot, _ in fit:
        pad = work_area(plot)
        clearing.update(pad)
        volume += sum(abs(plot["pad_y"]-n.s.height(p)) for p in pad)
    approach_cost = costs[approach[-1]]
    slope = sum(abs(n.s.height(a)-n.s.height(b)) for a, b in zip(lane, lane[1:]))
    trees = len(n.s.trees & clearing)
    # A short single row makes a good riverside street if its ends are at
    # similar distances from inland water. Avoid forcing this on broad greens.
    bank_alignment = abs(n.s.bank[lane[0]]-n.s.bank[lane[-1]]) if sides == 1 else 0
    score = (bank_alignment + 3*approach_cost + 5*volume + 21*trees + 9*slope
             + len((drive | set(walk))-n.paved) + distance(pt(length//2, 3), n.start))
    return score, fit, lane, walk, approach, pt


def try_green(n):
    """Consider terrain and removal cost across complete rows before reserving any part."""
    allowed = n.local[VILLAGE].intersection(n.s.cells)-n.clearance
    # Keep the guarded supply road clear of a second parallel street.
    allowed.difference_update(n.grain_road[5:])
    costs, parents, _ = cost_field(sorted(n.centers[VILLAGE]), allowed, n.s.weights)
    foot = n.local[VILLAGE]-n.reserved-set(n.grain_road[5:])
    evaluated = 0
    for sides, count, candidates in candidate_frontages(n, costs, allowed):
        best = None
        for candidate in candidates:
            test = evaluate(n, candidate, sides, count, parents, costs, foot)
            if test:
                evaluated += 1
                if best is None or test[0] < best[0]:
                    best = test
        if not best:
            continue
        score, fit, lane, walk, approach, pt = best
        n.add_road(approach, 3, "green_lane", VILLAGE)
        n.add_road(lane, 3, "green_lane", VILLAGE)
        n.add_road(walk, 1, "green_walk", VILLAGE)
        for site in fit:
            n.reserve(site)
        length = count*5
        poly = rectangle(pt(1, 2), pt(length, 5))
        frontage = green_entries(n.s, pt, length)
        door = pt(min(frontage, key=lambda u: abs(u-length//2)), 0)
        n.reserve_space("village_green", VILLAGE, poly, door, [plot["id"] for plot, _ in fit])
        n.public_spaces[-1].update(rows=sides, candidates_compared=evaluated)
        return pt, length, sides
    return None


def back_lane(n, group):
    """Add a lane behind crofts only when it shortens a walk to a working destination."""
    if not group:
        return
    pt, length, sides = group
    working = {"wheat_field", "landing", "pen", "workshop", "meadow", "watermill"}
    field = [p["road_access"] for p in n.plots if p["type"] in working]
    available = n.local[VILLAGE]-n.reserved-set(n.grain_road[3:])
    options = []
    # Try both ends of each rear boundary. Keep the lane if it saves actual steps.
    for v, rear in [(0, -10), (6, 15)][:sides]:
        for a, b in ((0, length+1), (length+1, 0)):
            sign = 1 if a < b else -1
            first = [pt(a, j) for j in range(v, rear, 1 if rear > v else -1)]
            first += [pt(u, rear) for u in range(a, b+sign, sign)]
            if not set(first) <= available or not usable(first, n.s.foot):
                continue
            old = walk_distances(first[0], n.paved, n.s.height)
            near = {p for p in field if old.get(p, 0) > len(first)+2
                    and distance(first[-1], p) <= 12}
            if not near:
                continue
            allowed = available.intersection(area(first[-1][0]-12, first[-1][1]-12, 25, 25))
            costs, parents, _ = cost_field([first[-1]], allowed-set(first[:-1]), n.s.foot)
            for q in sorted(near.intersection(costs)):
                path = first[:-1] + trace(parents, q)
                gain = old[q] - (len(path)-1)
                if gain >= 4 and len(path)-len(first) <= 14:
                    extra = set(path) - n.paved
                    options.append((gain - 3*len(extra & n.s.trees), gain, path))
    if options:
        score, gain, path = max(options)
        if score > 0:
            before = walk_distances(path[0], n.paved, n.s.height)[path[-1]]
            n.add_road(path, 1, "back_lane", VILLAGE)
            after = walk_distances(path[0], n.paved, n.s.height)[path[-1]]
            n.roads[-1]["walk_steps_saved"] = before-after
