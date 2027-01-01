"""Fit a service yard just inside the gate, keeping its middle free of traffic."""
from gdmc_routing import cost_field, distance, edge_key, neighbors, path_cost, trace


def move(point, direction, steps):
    return point[0] + steps * direction[0], point[1] + steps * direction[1]


def candidate_lanes(network):
    """Find two adjoining, nearly level frontages for unloading carts."""
    from gdmc_postwar import CITADEL, frontage, square

    s, gate = network.s, network.gate
    local = network.local[CITADEL]
    allowed = (local & s.cells) - network.clearance
    # Join the grain route at the gate only. Even a paved shoulder must not
    # connect the new lane to a different part of the guarded road.
    other_roads = network.paved - square(gate, 2)
    margin = other_roads | {q for p in other_roads for q in neighbors(p)}
    free = local - network.reserved - network.paved - margin - s.trees
    margin.update(network.reserved)
    costs, parents, _ = cost_field([gate], allowed & square(gate, 12), s.weights)
    approaches = [p for p in costs if 4 <= distance(p, gate) <= 12]
    approaches.sort(key=lambda p: (costs[p] + abs(distance(p, gate) - 6), p))
    for start in approaches[:96]:
        approach = trace(parents, start)
        dx, dz = start[0] - approach[-2][0], start[1] - approach[-2][1]
        forward = dx, dz
        # The two arms of the L each front a five-block side of the yard.
        first = [move(start, forward, i) for i in range(1, 7)]
        if not allowed.issuperset(first):
            continue
        corner, grain_access = first[-1], first[1]
        for side in ((-dz, dx), (dz, -dx)):
            second = [move(corner, side, i) for i in range(1, 7)]
            if not allowed.issuperset(second):
                continue
            market_access = second[3]
            _, polygon, yard = frontage(grain_access, side, 3, (5, 5))
            if not yard <= free:
                continue
            levels = list(map(s.height, yard | set(first) | set(second)))
            if max(levels) - min(levels) > 1 or min(levels) < s.height(gate) - 3:
                continue
            path = approach + first + second
            if len(set(path)) != len(path) or any(edge_key(a, b) not in s.weights
                                                  for a, b in zip(path, path[1:])):
                continue
            lane = {q for p in path for q in square(p, 1)}
            if not lane.isdisjoint(margin) or not lane.isdisjoint(yard):
                continue
            # Check the two steps from each road centre across its shoulder
            # to the ungraded yard, including crossfall at the road edge.
            if any(abs(s.height(move(p, d, 1)) - s.height(move(p, d, 2))) > 1
                   for p, d in ((grain_access, side), (market_access, (-dx, -dz)))):
                continue
            grain = grain_access, (-side[0], -side[1])
            market = market_access, forward
            yield path, polygon, lane | yard, grain, market


def try_court(network):
    """Compare whole layouts before reserving a lane, yard or either building."""
    from gdmc_postwar import CITADEL

    s = network.s
    best, best_cost = None, float("inf")
    for path, polygon, occupied, grain_site, market_site in candidate_lanes(network):
        cost = path_cost(path, s.weights)
        if cost >= best_cost:
            continue
        for granary_size, market_size, penalty in ((None, None, 0), ((5, 4), (6, 5), 12)):
            grain = network.site("granary", CITADEL, *grain_site, 3, granary_size)
            if not grain or not grain[1].isdisjoint(occupied):
                continue
            market = network.site("market", CITADEL, *market_site, 3, market_size)
            if not market or not market[1].isdisjoint(occupied | grain[1]):
                continue
            work = sum(abs(s.height(q) - plot["pad_y"])
                       for plot, pad in (grain, market) for q in pad)
            trees = len(s.trees & (grain[1] | market[1]))
            score = cost + penalty + 3 * work + 2 * trees
            if score < best_cost:
                best_cost = score
                best = path, polygon, grain_site[0], grain, market
            break
    if best is None:
        return False
    path, polygon, access, grain, market = best
    network.add_road(path, 3, "court_lane", CITADEL)
    network.reserve(grain)
    network.reserve(market)
    network.reserve_space("outer_court", CITADEL, polygon, access,
                          [grain[0]["id"], market[0]["id"]])
    return True
