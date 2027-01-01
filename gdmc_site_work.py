"""Small earthworks on dry building pads. All coordinates are local X,Z and absolute Y."""
from random import Random

from gdmc_regions import WOODED_BIOMES, area
from gdmc_routing import neighbors


# Waterfront structures keep their bank profile. Gardens keep the natural slope.
LEVEL = {"house", "barn", "gatehouse", "workshop", "granary", "market",
         "stables", "guard_post", "keep", "watchtower"}
CLEAR = LEVEL | {"pen", "wheat_field", "landing", "watermill"}


def demo_trees(terrain, seed):
    """Reproducible, spaced tree locations for synthetic examples only."""
    rng = Random(seed)
    biomes, water = terrain["biome_map"], terrain.get("water_mask")
    trees = [[False]*len(row) for row in biomes]
    for z in range(2, len(biomes)-2, 5):
        for x in range(2, len(biomes[z])-2, 5):
            i, j = x+rng.randrange(-1, 2), z+rng.randrange(-1, 2)
            wooded = any(k in biomes[j][i] for k in WOODED_BIOMES)
            if not (water and water[j][i]) and rng.random() < (.91 if wooded else .18):
                trees[j][i] = True
    return trees


def work_area(plot):
    (x, z), _, (end, bottom), _ = plot.get("house_site", plot["polygon"])
    return area(x, z, end-x, bottom-z)


def level_for(plot, survey, edge):
    """Choose a minimum-volume flat pad, keeping a walkable entrance and dry foundation."""
    pad = work_area(plot)
    heights = [survey.height(q) for q in pad]
    front = survey.height(edge)
    lo, hi = max(max(heights), front)-1, min(min(heights), front)+1
    # Avoid creating new retaining walls next to paths or gardens.
    for q in pad:
        for other in neighbors(q):
            if other in pad or other not in survey.land:
                continue
            y = survey.height(other)
            margin = max(1, abs(y-survey.height(q)))
            lo, hi = max(lo, y-margin), min(hi, y+margin)
        if plot["zone"] == "village":
            water = survey.height(survey.source[q])
            setback = 2 if plot["type"] in ("barn", "house") and survey.bank[q] <= 12 else 1
            lo = max(lo, water + setback)
    if plot["type"] == "watchtower":
        lo = max(lo, plot["entrance_height"])
    if lo > hi:
        return None
    return min(range(lo, hi+1), key=lambda y: (sum(abs(h-y) for h in heights), abs(y-front), y))


def summarize(plots, paved, survey):
    """Tree removal is limited to the final road widths and occupied footprints."""
    used = set(paved)
    grading = []
    for plot in plots:
        if plot["type"] not in CLEAR:
            continue
        pad = work_area(plot)
        used.update(pad)
        if "pad_y" in plot:
            for x, z in sorted(pad):
                old, new = survey.height((x, z)), plot["pad_y"]
                if old != new:
                    grading.append([x, z, old, new])
    return dict(trees=[list(p) for p in sorted(used & survey.trees)], grading=grading,
                cut_blocks=sum(max(0, old-new) for _, _, old, new in grading),
                fill_blocks=sum(max(0, new-old) for _, _, old, new in grading))
