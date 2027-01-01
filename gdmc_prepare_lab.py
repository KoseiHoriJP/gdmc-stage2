"""Inspect natural trees and translate approved site work to bounded Minecraft edits."""
from collections import defaultdict
from dataclasses import dataclass

from gdmc_site_work import CLEAR, work_area

AIR = "minecraft:air"
DIRT = "minecraft:dirt"
ROOTS = {DIRT, "minecraft:grass_block", "minecraft:coarse_dirt", "minecraft:podzol",
         "minecraft:rooted_dirt"}
SPECIES = ("oak", "birch", "spruce")
TRUNKS = {"minecraft:"+s+"_log": "minecraft:"+s+"_leaves" for s in SPECIES}
MAX_TRUNK = 10


def sample_points(area, points, request):
    """Read only tiles intersecting the sample, in local X/Z and absolute Y."""
    tiles = defaultdict(set)
    for x, y, z in points:
        if not (0 <= x < area.width and 0 <= z < area.depth and area.bottom <= y <= area.top):
            raise RuntimeError("Site work falls outside the build area. No placement attempted.")
        tiles[x//16, z//16, y//16].add((x, y, z))
    found = {}
    for tile in tiles.values():
        xs, ys, zs = zip(*tile)
        rows = request("/blocks", x=area.x+min(xs), y=min(ys), z=area.z+min(zs),
                       dx=max(xs)-min(xs)+1, dy=max(ys)-min(ys)+1, dz=max(zs)-min(zs)+1,
                       withinBuildArea="true", includeState="true")
        for row in rows:
            point = row["x"]-area.x, row["y"], row["z"]-area.z
            if point in tile:
                found[point] = (row["id"], row.get("state") or {})
        if not tile.issubset(found):
            raise RuntimeError("Incomplete block survey. Check the build area.")
    return found


def leaf(block):
    name, state = block
    return (name in TRUNKS.values() and state.get("persistent") == "false"
            and state.get("waterlogged", "false") == "false")


def tree_box(x, y, z):
    return {(x+i, y+j, z+k) for i in (-1, 0, 1) for k in (-1, 0, 1)
            for j in range(1, MAX_TRUNK+2)}


def straight_tree(x, y, z, blocks, ground, headroom):
    """Require one isolated vertical stem with a natural canopy, no branches or nests."""
    log = blocks[x, y+1, z][0]
    if log not in TRUNKS:
        return ()
    stem = []
    for j in range(1, MAX_TRUNK+1):
        q = x, y+j, z
        if blocks[q][0] != log:
            break
        if blocks[q][1].get("axis") != "y":
            return ()
        stem.append(q)
    if len(stem) < 3:
        return ()
    crown = 0
    for q in tree_box(x, y, z):
        if q in stem:
            continue
        name, _ = blocks[q]
        if leaf(blocks[q]):
            if name == TRUNKS[log] and abs(q[1] - stem[-1][1]) <= 1:
                crown += 1
        elif name not in headroom and not (q[1] == y+1 and name in ground):
            return ()
    return tuple(stem) if crown >= 4 else ()


@dataclass
class PreparedBuild:
    expected: dict
    changes: dict

    def __bool__(self):
        return bool(self.changes)


class Inspector:
    def __init__(self, area, terrain, columns, request, ground, headroom):
        self.area, self.heights, self.columns = area, terrain["heightmap"], columns
        self.request, self.ground, self.headroom = request, ground, headroom
        self.stems = {}
        points, possible = set(), []
        for (x, z), (base, feet, head) in columns.items():
            y = self.heights[z][x]
            if (base in ROOTS and feet in TRUNKS and 0 < x < area.width-1
                    and 0 < z < area.depth-1 and y+MAX_TRUNK+1 <= area.top):
                possible.append((x, y, z))
                points.update(tree_box(x, y, z))
            for j, name in enumerate((feet, head), 1):
                if name in TRUNKS.values():
                    points.add((x, y+j, z))
        self.observed = sample_points(area, points, request)
        for x, y, z in possible:
            stem = straight_tree(x, y, z, self.observed, ground, headroom)
            if stem:
                self.stems[x, z] = stem
        terrain["tree_mask"] = [[(x, z) in self.stems for x in range(area.width)]
                                for z in range(area.depth)]

    def clearable(self, x, z):
        if (x, z) in self.stems:
            return True
        y = self.heights[z][x]
        return all(name in self.headroom or (
            name in TRUNKS.values() and leaf(self.observed[x, y+j, z]))
                   for j, name in enumerate(self.columns[x, z][1:], 1))

    def plan(self, layout, paving):
        """Build one final target per block. Never assume air, soil or trunk identity."""
        info = layout["site_work"]
        grade = {(x, z): new for x, z, old, new in info["grading"]}
        occupied = set(paving)
        for plot in layout["plots"]:
            if plot["type"] in CLEAR:
                occupied.update(work_area(plot))
        points, trunks = set(), set()
        for x, z in info["trees"]:
            trunks.update(self.stems[x, z])
            points.update(tree_box(x, self.heights[z][x], z))
        for x, z in occupied:
            y = self.heights[z][x]
            target = grade.get((x, z), y)
            points.update((x, j, z) for j in range(min(y, target), max(y, target)+3))
        current = sample_points(self.area, points, self.request)
        if any(current[q] != self.observed[q] for q in self.observed.keys() & points):
            raise RuntimeError("Trees changed during the survey. Run a new preview.")
        edits = {p: AIR for p in sorted(trunks, key=lambda p: (-p[1], p))}
        soil = {}
        for x, z in sorted(occupied):
            y = self.heights[z][x]
            original = tuple(current[x, y+j, z][0] for j in range(3))
            if original != self.columns[x, z] or original[0] not in self.ground:
                raise RuntimeError(f"Unsafe or changed surface at ({x}, {z}). Run a new preview.")
            target = grade.get((x, z), y)
            if target < y:
                if current[x, target, z][0] not in self.ground:
                    raise RuntimeError(f"Unsupported cut at ({x}, {z}). Try another area.")
                soil[x, y, z] = AIR
            elif target > y:
                soil[x, target, z] = DIRT
            for j in range(y+1, target+3):
                q = x, j, z
                if q in trunks:
                    continue
                if leaf(current[q]):
                    edits[q] = AIR
                elif current[q][0] not in self.headroom:
                    raise RuntimeError(f"Obstruction at ({x}, {j}, {z}). No blocks placed.")
        # If a fill occupies a trunk base, replace that block directly in the soil phase.
        for point in soil:
            edits.pop(point, None)
        edits.update(soil)
        edits.update({(x, block["y"], z): block["id"] for (x, z), block in paving.items()})
        info["changes"] = [dict(x=x, y=y, z=z, before=current[x, y, z][0], after=target)
                           for (x, y, z), target in edits.items()]
        return PreparedBuild(current, edits)


def place(area, work, request, current_area):
    if current_area() != area or sample_points(area, work.expected, request) != work.expected:
        raise RuntimeError("The area, ground or trees changed after preview. Run again.")
    changes = list(work.changes.items())
    for start in range(0, len(changes), 512):
        if current_area() != area:
            raise RuntimeError("The build area changed during site work.")
        group = changes[start:start+512]
        blocks = [dict(x=area.x+x, y=y, z=area.z+z, id=name) for (x, y, z), name in group]
        result = request("/blocks", placements=blocks, withinBuildArea="true", spawnDrops="false")
        # A leaf may already have decayed after a log was removed. Verify actual IDs.
        if len(result) != len(group) or any(r.get("status") not in (0, 1) for r in result):
            raise RuntimeError("Minecraft reported an error during site work.")
    actual = sample_points(area, work.changes, request)
    missing = sum(actual[q][0] != name for q, name in changes)
    if missing:
        raise RuntimeError(f"{missing} site or road edits failed the in-world check.")
    print(f"Verified {len(changes)} site and road block changes.")
