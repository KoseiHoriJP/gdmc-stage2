"""Compare the same measurements across saved postwar Stage 2 plans, including old versions."""
from collections import defaultdict
import argparse
import csv
import json
from pathlib import Path
import sys

from gdmc_regions import area


def row_sizes(houses):
    """Aligned doors facing the same way, with at most two blocks between plot edges."""
    rows = defaultdict(list)
    for house in houses:
        x, z = house["entrance"]
        a, b = house["road_access"]
        low, _, high, _ = house["polygon"]
        direction = (x > a)-(x < a), (z > b)-(z < b)
        along = 1 if x != a else 0
        rows[direction, x if x != a else z].append((low[along], high[along]))
    for intervals in rows.values():
        stop, count = None, 0
        for start, end in sorted(intervals):
            if stop is not None and start-stop > 2:
                yield count
                count = 0
            stop, count = end, count+1
        yield count


def metrics(layout):
    plan = layout["postwar"]
    if plan["status"] != "planned":
        raise ValueError(plan["reason"])
    houses = [p for p in layout["plots"] if p["type"] == "house" and p["zone"] == "village"]
    rows = list(row_sizes(houses))
    surface = set()
    for road in layout["roads"]:
        w = road["width"]
        for x, z in road["centerline"]:
            surface.update(area(x-w//2, z-w//2, w, w))
    main = next(r for r in layout["roads"] if r["purpose"] == "grain_road")
    path = main["centerline"]
    headings = [(a-x, b-z) for (x, z), (a, b) in zip(path, path[1:])]
    spaces = {s["type"]: s["plot_ids"] for s in layout.get("public_spaces", [])}
    work = layout.get("site_work", {})
    return dict(homes=len(houses), in_rows_of_three_or_more=sum(n for n in rows if n >= 3),
                longest_row=max(rows, default=0),
                green_homes=len(spaces.get("village_green", [])), court=int("outer_court" in spaces),
                grain_steps=len(headings), turns=sum(a != b for a, b in zip(headings, headings[1:])),
                rise=main["elevation"]["ascent_blocks"], fall=main["elevation"]["descent_blocks"],
                paved=len(surface), trees=len(work.get("trees", [])),
                cut=work.get("cut_blocks", 0), fill=work.get("fill_blocks", 0),
                access=all(plan["checks"].get(key) for key in ("cart_access", "single_crossing", "local_access")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layouts", type=Path, nargs="+")
    writer = None
    for path in parser.parse_args().layouts:
        data = metrics(json.loads(path.read_text(encoding="utf-8")))
        if not writer:
            writer = csv.DictWriter(sys.stdout, fieldnames=["layout", *data])
            writer.writeheader()
        writer.writerow(dict(layout=str(path), **data))


if __name__ == "__main__":
    main()
