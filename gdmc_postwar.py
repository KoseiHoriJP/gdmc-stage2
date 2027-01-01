"""Two settlements on one guarded grain road. Only sites and access, no buildings."""
from collections import deque
from itertools import groupby
from math import exp, hypot, sin

from gdmc_court import try_court
from gdmc_village import try_green, back_lane
from gdmc_site_work import CLEAR, LEVEL, level_for, summarize, work_area
from gdmc_regions import WOODED_BIOMES, area, regional_metrics, walk_distances
from gdmc_routing import (DIRECTIONS, cost_field, distance, elevation_profile, neighbors,
                          path_cost, route, trace)

# Plot frontage and depth in blocks. Width here describes the reservation, not a house design.
SIZES = {
    "barn": (7, 6), "gatehouse": (6, 5), "wheat_field": (12, 17),
    "meadow": (8, 3), "pasture": (9, 8),
    "landing": (5, 3), "workshop": (6, 5), "pen": (8, 7), "watermill": (6, 5),
    "granary": (7, 6), "market": (9, 7), "stables": (7, 5), "guard_post": (4, 4),
    "keep": (8, 8), "watchtower": (3, 3), "ruins": (5, 4), "house": (5, 5),
}
VILLAGE, CITADEL, PASS = "village", "citadel", "pass"
MIN_RISE = 4
MIN_SPAN = 44
FARM_PLOTS = {"wheat_field", "pen", "meadow", "pasture"}
LAYERS = ("citadel", "village", "farmland", "meadow", "pasture", "housing", "waterfront")
SCORE_FOR = {"barn": "village", "wheat_field": "farmland", "house": "housing",
             "pen": "pasture", "meadow": "meadow", "pasture": "pasture",
             "landing": "waterfront", "watermill": "waterfront",
             "workshop": "waterfront", "ruins": "housing"}


def valley_terrain():
    """A river terrace, two shoulders and a high plateau. No site coordinates are encoded."""
    terrain = {"heightmap": [], "water_mask": [], "biome_map": []}
    for z in range(112):
        heights, mask, biomes = [], [], []
        for x in range(208):
            bank = abs(x - (18 + 5 * sin(z / 15) + 2 * sin(z / 6)))
            wet = bank < 5
            t = min(1, max(0, (x - 68 + 3 * sin(z / 10)) / 91))
            rise = 20 * t * t * (3 - 2 * t)
            for a, b, w, d, peak in ((110, 52, 19, 22, 28), (120, 0, 22, 17, 14),
                                      (94, 108, 18, 19, 14), (201, 36, 12, 21, 8)):
                rise += peak * exp(-((x-a)/w)**2 - ((z-b)/d)**2)
            heights.append(63 if wet else 64 + min(2, int((bank-5) / 3)) + round(rise))
            mask.append(wet)
            forest = (x - 63)**2 + (z - 16)**2 < 16**2 or (x - 128)**2 + (z - 96)**2 < 18**2
            biomes.append("river" if wet else "forest" if forest else "plains")
        for key, row in zip(("heightmap", "water_mask", "biome_map"), (heights, mask, biomes)):
            terrain[key].append(row)
    return terrain


def square(point, radius):
    x, z = point
    return area(x - radius, z - radius, radius * 2 + 1, radius * 2 + 1)


def flood_bank(land, water):
    """Remember the nearest actual inland water cell, not just its biome."""
    bank, source = {}, {}
    queue = deque()
    for wet in sorted(water):
        for p in neighbors(wet):
            if p in land and p not in bank:
                bank[p], source[p] = 1, wet
                queue.append(p)
    while queue:
        p = queue.popleft()
        for q in neighbors(p):
            if q in land and q not in bank:
                bank[q], source[q] = bank[p] + 1, source[p]
                queue.append(q)
    return bank, source


def score_land(land, cells, water, height, biome, relief, prepare=False, trees=()):
    """Rank local terrain first. Exact plot fit, access and network tests are separate."""
    bank, source = flood_bank(land, water)
    scores = {key: {} for key in LAYERS}
    baseline = min(map(height, cells), default=0)
    for p in land:
        level = height(p)
        wet = source.get(p)
        d = bank.get(p, 999)
        above = level - (height(wet) if wet is not None else baseline)
        forest = any(word in biome(p) for word in WOODED_BIOMES)
        step = max((abs(height(q)-level) for q in neighbors(p) if q in land), default=0)
        ease = max(0, 48 - min(36, 6 * relief[p]) - 9 * step - 12 * forest)
        # Scores are on a 0–100 scale. The same local relief has different uses at different Y.
        # The lowest strip by the water is a hay meadow candidate. A survey
        # cannot see seasonal floods, so treat this as a conservative setback.
        low_bank = above <= 1 and d <= 12
        dry = above >= 1 and not low_bank
        poor_soil = any(k in biome(p) for k in ("desert", "badlands", "beach", "snow", "ice"))
        if p in cells:
            scores["citadel"][p] = min(100, ease + min(52, max(0, level-baseline) * 3))
            if 5 <= d <= 32 and dry:
                scores["village"][p] = max(0, ease + 44 - 2 * abs(d-15)
                                            - 3 * abs(above-3) + 8 * ("river" in biome(wet)))
        if dry and d >= 3 and relief[p] <= 5:
            scores["housing"][p] = max(0, ease + 52 - min(12, max(0, d-25)))
        if wet is not None and not poor_soil and (not forest or prepare):
            if low_bank and above >= 0 and relief[p] <= 5 and not forest and p not in trees:
                scores["meadow"][p] = max(0, ease + 52 - 3 * abs(d-3))
            if dry and d >= 4 and above <= 10 and relief[p] <= 5:
                scores["farmland"][p] = max(0, ease + 52 - abs(d-19) - 3 * abs(above-3))
            if dry and d >= 5 and relief[p] <= 10 and not forest:
                # Prefer the edge of the arable land or a gentle slope for grazing.
                scores["pasture"][p] = max(0, 100 - 4*abs(relief[p]-3) - 2*max(0, 24-d) - 8*step)
        if d <= 8 and -1 <= above <= 5:
            scores["waterfront"][p] = max(0, ease + 52 - 6 * (d-1) - 4 * abs(above-1))
        if p in trees:
            for key in ("village", "citadel", "housing", "farmland", "pasture", "waterfront"):
                if p in scores[key]:
                    scores[key][p] = max(0, scores[key][p]-12)
    return scores, bank, source


def candidates(layer, cells, limit, spacing):
    """Keep geographically separate alternatives instead of scoring one hill repeatedly."""
    selected = []
    for p in sorted((p for p, s in layer.items() if s > 0 and p in cells),
                    key=lambda p: (-layer[p], p)):
        if all(distance(p, q) >= spacing for q in selected):
            selected.append(p)
            if len(selected) == limit:
                break
    return selected


def rank_pairs(scores, cells, height, weights):
    # Prefer enough open land around an entrance for fields or a castle service yard.
    options = {}
    for layer in ("village", "citadel"):
        ranking = {}
        for (x, z), score in scores[layer].items():
            if score < (35 if layer == "village" else 22):
                continue
            room = sum((x+i, z+j) in cells and abs(height((x+i, z+j))-height((x, z))) <= 2
                       for i in (-12, -6, 0, 6, 12) for j in (-12, -6, 0, 6, 12))
            if room >= (8 if layer == "village" else 6):
                if layer == "village":
                    # Include fields around the village when comparing barn sites.
                    farm = scores["farmland"]
                    arable = sum(farm.get((x+i, z+j), 0) >= 40
                                 for i in range(-24, 25, 8) for j in range(-24, 25, 8))
                    score += arable // 2
                ranking[x, z] = score + 2 * room
        options[layer] = ranking
    low, high = options["village"], options["citadel"]
    villages = candidates(low, cells, 7, 16)
    if not villages:
        return []
    threshold = min(map(height, villages))+MIN_RISE
    gates = candidates({p: value for p, value in high.items() if height(p) >= threshold}, cells, 24, 7)
    pairs = []
    for start in villages:
        possible = [p for p in gates if height(p) >= height(start) + MIN_RISE
                    and hypot(p[0]-start[0], p[1]-start[1]) >= MIN_SPAN]
        if not possible:
            continue
        # One shortest-cost field tests all candidate gates, including accessibility.
        costs, _, _ = cost_field([start], cells, weights)
        for end in possible:
            if end in costs:
                span = distance(start, end)
                excess = costs[end] - span - 6 * (height(end)-height(start))
                rank = 3 * (low[start] + high[end]) - excess - abs(span-100) * .45
                pairs.append((-rank, start, end))
    return sorted(pairs)


def frontage(center, direction, width, size):
    """Return the entrance and a rectangular reservation completely outside a road."""
    dx, dz = direction
    face, depth = size
    x, z = center[0] + dx * (width//2+1), center[1] + dz * (width//2+1)
    left = x + min(0, dx*(depth-1)) - abs(dz) * (face//2)
    top = z + min(0, dz*(depth-1)) - abs(dx) * (face//2)
    right = left + (depth if dx else face)
    bottom = top + (face if dx else depth)
    polygon = [(left, top), (right, top), (right, bottom), (left, bottom)]
    return (x, z), polygon, area(left, top, right-left, bottom-top)


def subdivide(polygon, axis, cuts):
    """Split an axis-aligned reservation at absolute X or Z boundaries."""
    low, _, high, _ = polygon
    boundaries = [low[axis], *cuts, high[axis]]
    parts = []
    for u, v in zip(boundaries, boundaries[1:]):
        x, z = low
        right, bottom = high
        if axis == 0:
            x, right = u, v
        else:
            z, bottom = u, v
        parts.append([(x, z), (right, z), (right, bottom), (x, bottom)])
    return parts


def split_front(polygon, direction, length):
    """Return a road-facing band and the land behind it, in that order."""
    axis = 0 if direction[0] else 1
    forward = direction[axis] == 1
    cut = polygon[0][axis]+length if forward else polygon[2][axis]-length
    parts = subdivide(polygon, axis, [cut])
    return parts if forward else parts[::-1]


def open_field(polygon, direction):
    """Every long strip meets the same turning space at the end of the field."""
    headland, crops = split_front(polygon, direction, 2)
    axis = 1 if direction[0] else 0
    start, stop = crops[0][axis], crops[2][axis]
    count = max(2, (stop-start+1)//3)
    cuts = [start + (stop-start)*i//count for i in range(1, count)]
    return headland, subdivide(crops, axis, cuts)


def sightline(origin, target, height, land):
    """Terrain-only view from a lookout four blocks above ground to a road user."""
    dx, dz = target[0]-origin[0], target[1]-origin[1]
    n = max(abs(dx), abs(dz))
    eye = height(origin) + 4
    for i in range(1, n):
        p = origin[0] + round(dx*i/n), origin[1] + round(dz*i/n)
        if p not in land or height(p) >= eye + (height(target)+1-eye)*i/n:
            return False
    return True


class Network:
    """Temporary plan for a single site pair. Failed attempts are discarded in full."""
    def __init__(self, survey, start, gate):
        self.s = survey
        self.start, self.gate = start, gate
        self.roads, self.plots, self.public_spaces = [], [], []
        self.paved, self.reserved, self.clearance = set(), set(), set()
        self.centers = {VILLAGE: {start}, CITADEL: {gate}}
        self.radius = min(36, (hypot(gate[0]-start[0], gate[1]-start[1])-12)/2)
        self.local = {}
        for zone, (x, z) in ((VILLAGE, start), (CITADEL, gate)):
            r = int(self.radius)
            self.local[zone] = {p for p in square((x, z), r)
                                if p in self.s.land and hypot(p[0]-x, p[1]-z) <= self.radius}

    def add_road(self, path, width, purpose, zone):
        if len(path) < 2:
            return
        kind = "side_street" if width == 3 else "footpath"
        if purpose == "grain_road":
            kind = "main_street"
        elif purpose in ("wheat_field", "granary", "landing"):
            kind = "collector_street"
        regions = [reg for reg, _ in groupby(self.s.region(p) for p in path)]
        self.roads.append(dict(type=kind, width=width, purpose=purpose, zone=zone,
                               centerline=path, regions=regions, elevation=elevation_profile(path, self.s.height)))
        for p in path:
            self.paved.update(square(p, width//2))
        if zone in self.centers and width == 3:
            self.centers[zone].update(path)

    def site(self, role, zone, p, direction, width, size=None):
        if role == "house" and zone == VILLAGE and size is None:
            # Keep the frontage fixed, shortening the rear garden where land is scarce.
            return (self.site(role, zone, p, direction, width, (5, 10))
                    or self.site(role, zone, p, direction, width, (5, 8)))
        door, poly, pad = frontage(p, direction, width, size or SIZES[role])
        s = self.s
        if (not pad <= (s.land if zone == PASS else self.local[zone])
                or not pad.isdisjoint(self.paved) or not pad.isdisjoint(self.reserved)):
            return None
        # A cart centerline is two blocks from the door. Check the actual intervening edge.
        dx, dz = direction
        if role != "ruins":
            edge = p[0] + dx * (width//2), p[1] + dz * (width//2)
            if not (s.prepare and role in LEVEL) and abs(s.height(edge) - s.height(door)) > 1:
                return None
        layer = SCORE_FOR.get(role, "citadel")
        if zone == VILLAGE and role in ("barn", "house") and not pad <= s.scores["housing"].keys():
            return None
        if role in FARM_PLOTS:
            quality = [s.scores[layer].get(q, 0) for q in pad]
            if min(quality) < 30:
                return None
        limits = s.limits(pad)
        if not limits:
            return None
        bank = min(s.bank.get(q, 999) for q in pad)
        if role in ("landing", "watermill") and bank != 1:
            return None
        if role == "landing" and not any(0 <= s.height(q) - s.height(w) <= 3
                                         for q in pad for w in neighbors(q) if w in s.water):
            return None
        if role == "workshop" and bank > 5:
            return None
        if role == "watermill" and not s.has_drop(pad):
            return None
        if role == "wheat_field" and limits["site_relief_blocks"] > 1:
            return None
        if zone == VILLAGE and role not in ("landing", "watermill", "meadow"):
            if any(q not in s.source or s.height(q) <= s.height(s.source[q]) for q in pad):
                return None
        if zone == CITADEL and min(map(s.height, pad)) < s.height(self.gate)-3:
            return None
        if zone == VILLAGE:
            limits.update(max_floors=1, max_height_blocks=5)
        if role in FARM_PLOTS or role == "ruins":
            limits.update(max_floors=0, max_height_blocks=0)
        score = s.scores[layer].get(p if role in ("barn", "gatehouse") else door, 0)
        if role in FARM_PLOTS:
            score = round(sum(quality) / len(quality))
        plot = dict(type=role, zone=zone, polygon=poly, entrance=door,
                    entrance_height=s.height(door), road_access=p if role != "ruins" else None,
                    region=s.region(door), building_limits=limits, suitability_layer=layer, suitability=score)
        if zone == VILLAGE and all(q in s.source for q in pad):
            heights = [s.height(q) - s.height(s.source[q]) for q in pad]
            plot["height_above_water"] = [min(heights), max(heights)]
        if role == "wheat_field":
            plot["headland"], plot["strips"] = open_field(poly, direction)
        if role == "house" and zone == VILLAGE:
            plot["house_site"], plot["croft"] = split_front(poly, direction, 5)
        if s.prepare:
            if role in LEVEL:
                target = level_for(plot, s, edge)
                if target is None:
                    return None
                plot.update(pad_y=target, natural_entrance_height=plot["entrance_height"],
                            entrance_height=target)
                if "height_above_water" in plot:
                    foundation = work_area(plot)
                    margins = [(target if q in foundation else s.height(q))-s.height(s.source[q])
                               for q in pad]
                    plot["height_above_water"] = [min(margins), max(margins)]
            if role not in CLEAR and role != "ruins" and not pad.isdisjoint(s.trees):
                return None
        return plot, pad

    def reserve(self, candidate):
        plot, pad = candidate
        plot["id"] = len(self.plots)+1
        self.plots.append(plot)
        self.reserved.update(pad)
        for p in pad:
            self.clearance.update(square(p, 1))

    def reserve_space(self, kind, zone, polygon, access, plot_ids):
        """An open space is protected from paving, construction and site work."""
        (x, z), _, (end, bottom), _ = polygon
        pad = area(x, z, end-x, bottom-z)
        self.reserved.update(pad)
        self.clearance.update(area(x-1, z-1, end-x+2, bottom-z+2))
        self.public_spaces.append(dict(type=kind, zone=zone, polygon=polygon, access=access,
                                       plot_ids=plot_ids))

    def anchor(self, role, zone, p, other):
        # Leave the approach facing the other settlement free.
        for d in sorted(DIRECTIONS, key=lambda d: -distance((p[0]+d[0], p[1]+d[1]), other)):
            fit = self.site(role, zone, p, d, 3)
            if not fit:
                fit = self.site(role, zone, p, d, 3, (5, 4))
            if fit:
                self.reserve(fit)
                return True
        return False

    def connect(self, role, zone, target_distance, width=3, size=None):
        """Grow one branch from the existing network to a suitable reserved parcel."""
        s = self.s
        anchor = self.start if zone == VILLAGE else self.gate
        if width == 3:
            allowed = self.local[zone].intersection(s.cells) - self.clearance
            weights = s.weights
        else:
            allowed = self.local[zone] - self.reserved
            weights = s.foot
        sources = self.centers[zone]
        if role in ("pen", "pasture"):
            # Keep the full width of both livestock routes off the guarded road.
            margin = 1 + width//2
            for q in self.grain_road:
                allowed.difference_update(square(q, margin))
        if role == "pasture":
            # A droveway starts at the pen. It cannot pass through the crops or use the pass.
            pen = next(plot for plot in self.plots if plot["type"] == "pen")
            anchor = pen["road_access"]
            sources = {anchor}
        costs, parents, _ = cost_field(sorted(sources), allowed, weights)
        scores = s.scores[SCORE_FOR.get(role, "citadel")]
        def key(p):
            d = distance(p, anchor)
            quality = scores.get(p, 0)
            if role == "keep":
                quality += 10 * (s.height(p) - s.height(anchor))
            return 3*abs(d-target_distance) + costs[p] - quality, p

        options = []
        for p in sorted(costs, key=key):
            if options and (len(options) >= 12 or key(p)[0] > options[0][1]+8):
                break
            if role == "meadow" and s.bank.get(p, 999) > 14:
                continue
            if role == "pasture" and distance(p, anchor) < 5:
                continue
            if zone == CITADEL and s.height(p) < s.height(anchor)-4:
                continue
            if role == "house" and (distance(p, anchor) < 18 or costs[p] < 9):
                continue
            if role in ("landing", "watermill", "workshop") and s.bank.get(p, 999) > 12:
                continue
            if (role in ("wheat_field", "market", "granary", "keep")
                    and distance(p, anchor) < (4 if size else 6)):
                continue
            # At this road access compare all feasible orientations of a farm parcel.
            best, path = None, None
            for direction in DIRECTIONS:
                candidate = self.site(role, zone, p, direction, width, size)
                if candidate is None:
                    continue
                if path is None:
                    path = trace(parents, p)
                if any(not square(q, width//2).isdisjoint(candidate[1]) for q in path):
                    continue
                if s.prepare:
                    # Compare the actual pad, road width and trunk locations before clearing.
                    plot, _ = candidate
                    pad = work_area(plot)
                    grade = sum(abs(plot["pad_y"]-s.height(q)) for q in pad) if "pad_y" in plot else 0
                    built = {cell for q in path for cell in square(q, width//2)}
                    trees = len(s.trees & ((built-self.paved) | pad))
                    rank = key(p)[0] + 2*grade + 7*trees - plot["suitability"]/2
                    options.append((rank, key(p)[0], candidate, path))
                elif best is None or candidate[0]["suitability"] > best[0]["suitability"]:
                    best = candidate
                if not s.prepare and role not in FARM_PLOTS:
                    break
            if best:
                options.append((0, 0, best, path))
                break
        if not options:
            return False
        _, _, selected, path = min(options, key=lambda item: item[0])
        if role == "pasture":
            selected[0]["pen_id"] = pen["id"]
        self.reserve(selected)
        self.add_road(path, width, role, zone)
        return True

    def houses(self, zone, count):
        """Fill lane frontages first, extending a lane only for an underserved neighborhood."""
        before = len(self.plots)
        self.fill_frontage(zone, count)
        if len(self.plots)-before < count//2 and self.connect("house", zone, 25):
            self.fill_frontage(zone, count-(len(self.plots)-before))

    def fill_frontage(self, zone, count):
        anchor = self.start if zone == VILLAGE else self.gate
        if self.s.prepare:
            # A second pass adds homes only on unused street frontages. Rank
            # complete pads so an empty, level plot can beat a nearer wooded one.
            options = []
            for p in sorted(self.centers[zone]):
                for d in DIRECTIONS:
                    site = self.site("house", zone, p, d, 3)
                    if not site:
                        continue
                    plot = site[0]
                    pad = work_area(plot)
                    work = sum(abs(plot["pad_y"]-self.s.height(q)) for q in pad)
                    penalty = 2*work + 8*len(self.s.trees & pad)
                    options.append((penalty+distance(p, anchor), p, d))
            for _, p, d in sorted(options):
                site = self.site("house", zone, p, d, 3)
                if site:
                    self.reserve(site)
                    count -= 1
                    if count <= 0:
                        break
            return
        for p in sorted(self.centers[zone], key=lambda q: (distance(q, anchor), q)):
            for d in DIRECTIONS:
                house = self.site("house", zone, p, d, 3)
                if house:
                    self.reserve(house)
                    count -= 1
                    if not count:
                        return

    def lookout(self, path):
        """The checkpoint is a road cross section. The tower stands beside it."""
        s = self.s
        choices = []
        mid = len(path)//2
        margin = max(9, len(path)//6)
        for i in range(margin, len(path)-margin):
            p = path[i]
            dx, dz = p[0]-path[i-1][0], p[1]-path[i-1][1]
            if path[i+1] != (p[0]+dx, p[1]+dz):
                continue
            cut = [(p[0]+j*dz, p[1]-j*dx) for j in (-1, 0, 1)]
            for sign in (-1, 1):
                d = (sign*dz, -sign*dx)
                for offset in range(2, 8):
                    tip = p[0]+d[0]*offset, p[1]+d[1]*offset
                    if tip not in s.land or tip in self.reserved or tip in self.paved:
                        continue
                    fit = self.site("watchtower", PASS, tip, d, 1)
                    if not fit:
                        continue
                    door = fit[0]["entrance"]
                    if s.height(door) < s.height(p) or not sightline(door, p, s.height, s.land):
                        continue
                    value = abs(i-mid) + offset - 3*min(5, s.height(door)-s.height(p))
                    choices.append((value, i, tip, cut, fit))
        for _, i, tip, cut, fit in sorted(choices, key=lambda v: v[:3]):
            p = path[i]
            allowed = (square(p, 9) & s.land) - self.reserved - fit[1]
            trail, _ = route(p, tip, allowed, s.height, weights=s.foot)
            if trail and len(trail) <= 14:
                self.reserve(fit)
                self.add_road(trail, 1, "watchtower", PASS)
                return cut
        return None

    def validate(self, cut):
        height = self.s.height
        cart = {p for road in self.roads if road["width"] > 1 for p in road["centerline"]}
        reachable = walk_distances(self.start, cart, height)
        full = walk_distances(self.start, self.paved, height)
        closed = self.paved.difference(cut)
        left = walk_distances(self.start, closed, height)
        right = walk_distances(self.gate, closed, height)
        if self.gate in left or not self.reserved.isdisjoint(self.paved):
            return False
        for space in self.public_spaces:
            side = left if space["zone"] == VILLAGE else right
            if space["access"] not in side:
                return False
        for plot in self.plots:
            p = plot["road_access"]
            if p is None:
                continue
            if p not in full or (plot["zone"] == VILLAGE and p not in left
                                 or plot["zone"] == CITADEL and p not in right):
                return False
            if plot["type"] in ("wheat_field", "barn", "granary", "gatehouse", "landing", "meadow", "pen") and p not in reachable:
                return False
        return True

    def plan(self):
        s = self.s
        if not (self.anchor("barn", VILLAGE, self.start, self.gate)
                and self.anchor("gatehouse", CITADEL, self.gate, self.start)):
            return False
        # Secure the arable land and its approach before sending the grain road uphill.
        field = (self.connect("wheat_field", VILLAGE, 19)
                 or self.connect("wheat_field", VILLAGE, 18, size=(10, 14))
                 or self.connect("wheat_field", VILLAGE, 15, size=(8, 10)))
        if not field:
            return False
        allowed = s.cells-self.clearance
        path, cost = route(self.start, self.gate, allowed, s.height, weights=s.weights)
        if not path:
            return False
        if s.prepare:
            # A cart can take a slightly longer contour route to avoid tight turns
            # or successive climbs. Keep the base metric comparable across modes.
            other, _ = route(self.start, self.gate, allowed, s.height, weights=s.weights,
                             turn_cost=3, grade_cost=5)
            if other and len(other)-1 <= 1.18*(len(path)-1):
                path, cost = other, path_cost(other, s.weights)
        self.grain_road = path
        self.add_road(path, 3, "grain_road", PASS)
        # Keep the supply route first in the public road list.
        self.roads.insert(0, self.roads.pop())
        self.road_cost = cost
        self.cut = self.lookout(path)
        if not self.cut:
            return False
        if not self.connect("landing", VILLAGE, 22):
            return False
        court = s.prepare and try_court(self)
        facilities = [] if court else [("granary", 12, 3, (5, 4)), ("market", 20, 3, (6, 5))]
        for role, steps, width, small in facilities + [("keep", 24, 1, (5, 5))]:
            if not (self.connect(role, CITADEL, steps, width)
                    or self.connect(role, CITADEL, steps//2, width, small)):
                return False
        self.connect("guard_post", CITADEL, 5, 1)
        self.connect("stables", CITADEL, 17)
        if s.water_changes:
            self.connect("watermill", VILLAGE, 17)
        self.connect("workshop", VILLAGE, 15)
        group = try_green(self) if s.prepare else None
        if any(q in s.scores["meadow"] for q in self.local[VILLAGE]):
            self.connect("meadow", VILLAGE, 20)
        if (self.connect("pen", VILLAGE, 14)
                or (s.prepare and self.connect("pen", VILLAGE, 10, size=(5, 4)))):
            if not self.connect("pasture", VILLAGE, 15, 1) and s.prepare:
                self.connect("pasture", VILLAGE, 12, 1, (6, 5))
        # Reserve an abandoned cluster near the former village perimeter. It gets no traffic.
        for p in path[len(path)//6:len(path)//2]:
            for d in DIRECTIONS:
                ruins = self.site("ruins", PASS, p, d, 3) or self.site("ruins", PASS, p, d, 3, (4, 3))
                if ruins:
                    self.reserve(ruins)
                    break
            if ruins:
                break
        else:
            return False
        if group:
            back_lane(self, group)
            count = len(self.public_spaces[-1]["plot_ids"])
            self.fill_frontage(VILLAGE, 12-count)
        else:
            self.houses(VILLAGE, 12)
        self.houses(CITADEL, 5)
        occupied = any(p["type"] == "house" and p["zone"] == VILLAGE for p in self.plots)
        return occupied and self.validate(self.cut)


class Survey:
    """Read-only terrain shared by all attempts to place the two settlements."""
    def __init__(self, land, water, cells, height, biome, relief, limits, region, weights, foot,
                 prepare=False, trees=None):
        self.land, self.water, self.cells = land, water, cells
        self.height, self.limits, self.region = height, limits, region
        self.weights, self.foot = weights, foot
        self.prepare, self.trees = prepare, trees or set()
        self.scores, self.bank, self.source = score_land(
            land, cells, water, height, biome, relief, prepare, self.trees)
        self.water_changes = any(height(p) != height(q) for p in water for q in neighbors(p) if q in water)

    def has_drop(self, pad):
        """Only use an observed change in water surface along a connected local watercourse."""
        start = {self.source[p] for p in pad if self.bank.get(p) == 1}
        seen = set(start)
        for _ in range(8):
            start = {q for p in start for q in neighbors(p) if q in self.water and q not in seen}
            seen.update(start)
        return bool(seen) and max(map(self.height, seen)) > min(map(self.height, seen))


def plan_settlements(result, survey, score_maps=None):
    s = survey
    if score_maps is not None:
        score_maps.update(s.scores)
    if s.prepare:
        result["public_spaces"] = []
        result["site_work"] = summarize([], set(), s)
    theme = result["postwar"] = {"status": "unsuitable", "attempts": 0}
    result["coverage"]["target_percent"] = None
    if not s.water or not s.source:
        theme["reason"] = "No inland water. Select a river or lake with a dry bank."
        return
    pairs = rank_pairs(s.scores, s.cells, s.height, s.weights)
    theme["candidate_pairs"] = len(pairs)
    if not pairs:
        theme["reason"] = ("No connected river terrace and high ground with enough space. "
                           "Include a wider dry bank and a gentle climb of at least four blocks.")
        return
    # A gate may be accessible but too cramped. Alternate sites on both ends of the route.
    attempts, ranked = {}, []
    for rank, start, end in pairs:
        n = attempts.get(end, 0) + attempts.get(start, 0)
        ranked.append((rank + n*9, start, end))
        for p in (start, end):
            attempts[p] = attempts.get(p, 0)+1
    for _, start, end in sorted(ranked)[:16]:
        theme["attempts"] += 1
        network = Network(s, start, end)
        if network.plan():
            break
    else:
        theme["reason"] = ("The shortlisted sites could not fit a connected field, village, "
                           "guarded crossing and citadel. Try a wider, less obstructed area.")
        return

    main = network.roads[0]
    result["roads"], result["plots"] = network.roads, network.plots
    if s.prepare:
        result["public_spaces"] = network.public_spaces
        result["site_work"] = summarize(network.plots, network.paved, s)
    for plot in network.plots:
        if plot["road_access"] is not None:
            result["destinations"].setdefault(plot["type"], plot["road_access"])
    result["region_root"] = s.region(start)
    cut_at = main["centerline"].index(network.cut[1])
    result["region_connections"] = [dict(
        kind="land", role="backbone", regions=[s.region(start), s.region(end)],
        gateways=main["centerline"][cut_at:cut_at+2],
        centerline=main["centerline"], elevation=main["elevation"],
        cost=network.road_cost, length_blocks=len(main["centerline"])-1)]
    result["regional_metrics"] = regional_metrics(result["region_connections"], [start, end], s.weights)
    theme.update(status="planned", village=start, citadel=end, checkpoint=network.cut,
                 grain_road_steps=len(main["centerline"])-1, grain_road_cost=network.road_cost,
                 checks={"cart_access": True, "single_crossing": True, "local_access": True},
                 omitted=sorted(SIZES.keys()-{p["type"] for p in network.plots}))
    # Keep the natural regions, with junctions on the actual cart network.
    hubs = {}
    for road in network.roads:
        if road["width"] > 1:
            for p in road["centerline"]:
                hubs.setdefault(s.region(p), p)
    for p in (start, end):
        hubs[s.region(p)] = p
    for r in result["regions"]:
        if r["id"] in hubs:
            r.update(junction=hubs[r["id"]], junction_reachable=True, access="road", status="connected")
