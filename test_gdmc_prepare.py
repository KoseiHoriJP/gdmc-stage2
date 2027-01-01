"""Check planned clearing and grading against the original survey and road raster."""
import unittest

from gdmc_regions import area, walk_distances
from gdmc_routing import neighbors
from gdmc_stage2 import demo_terrain, footprint, plan_layout


NATURAL = {"meadow", "pasture", "ruins"}
UNLEVELLED = NATURAL | {"wheat_field", "pen", "landing", "watermill"}


def site_cells(plot):
    (x, z), _, (end, bottom), _ = plot.get("house_site", plot["polygon"])
    return area(x, z, end - x, bottom - z)


class SiteWorkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        terrain = demo_terrain("valley")
        heights = terrain["heightmap"]
        cls.water = terrain["water_mask"]
        # Lowland hummocks and highland depressions exercise both cut and fill.
        for z, row in enumerate(heights):
            for x, y in enumerate(row):
                if x % 5 == z % 5 == 0 and y in (66, 86):
                    row[x] += 1 if x < 70 else -1
        cls.original = {(x, z): y for z, row in enumerate(heights) for x, y in enumerate(row)}
        cls.blocked = [[x == 100 and 70 <= z < 80 for x in range(len(row))]
                       for z, row in enumerate(heights)]
        cls.trees = [[not wet and (x + 2*z) % 43 == 0 for x, wet in enumerate(row)]
                     for z, row in enumerate(cls.water)]
        terrain.update(tree_mask=cls.trees, blocked_mask=cls.blocked)
        cls.layout = plan_layout(**terrain, postwar=True, prepare=True)
        cls.paved = {q for road in cls.layout["roads"] for p in road["centerline"]
                     for q in footprint(p, road["width"])}

    def test_only_clear_trees_in_active_footprints(self):
        self.assertEqual(self.layout["postwar"]["status"], "planned")
        active = self.paved.copy()
        for plot in self.layout["plots"]:
            if plot["type"] not in NATURAL:
                active.update(site_cells(plot))
        for x, z in active:
            self.assertFalse(self.water[z][x] or self.blocked[z][x], (x, z))
        expected = {(x, z) for x, z in active if self.trees[z][x]}
        self.assertTrue(expected & self.paved)
        self.assertTrue(expected - self.paved)
        self.assertCountEqual(map(tuple, self.layout["site_work"]["trees"]), expected)

    def test_grading_matches_pads_and_preserves_frontage(self):
        work = self.layout["site_work"]
        expected = []
        reachable = walk_distances(self.layout["postwar"]["village"], self.paved, self.original.get)
        for plot in self.layout["plots"]:
            if plot["type"] in UNLEVELLED:
                self.assertNotIn("pad_y", plot)
                continue
            level = plot["pad_y"]
            pad = site_cells(plot)
            self.assertIn(plot["entrance"], pad)
            self.assertEqual(plot["entrance_height"], level)
            self.assertEqual(plot["natural_entrance_height"], self.original[plot["entrance"]])
            self.assertTrue(pad.isdisjoint(self.paved))
            self.assertTrue(any(q in reachable and abs(level - self.original[q]) <= 1
                                for q in neighbors(plot["entrance"])), plot["type"])
            for x, z in pad:
                old = self.original[x, z]
                if level != old:
                    self.assertEqual(abs(level - old), 1)
                    expected.append((x, z, old, level))
        self.assertCountEqual(map(tuple, work["grading"]), expected)
        cut = sum(old > new for x, z, old, new in expected)
        fill = len(expected) - cut
        self.assertGreater(min(cut, fill), 0)
        self.assertEqual((work["cut_blocks"], work["fill_blocks"]), (cut, fill))
        for road in self.layout["roads"]:
            self.assertEqual(road["elevation"]["surface_y"],
                             [self.original[p] for p in road["centerline"]])

    def test_opt_in_and_grid_validation(self):
        terrain = demo_terrain("river")
        with self.assertRaises(ValueError):
            plan_layout(**terrain, prepare=True)
        with self.assertRaises(ValueError):
            plan_layout(**terrain, postwar=True, tree_mask=terrain["water_mask"])
        ragged = [[False] * len(row) for row in terrain["heightmap"]]
        ragged[-1].pop()
        for mask in ([[True]], ragged):
            with self.assertRaises(ValueError):
                plan_layout(**terrain, postwar=True, prepare=True, tree_mask=mask)
        self.assertNotIn("site_work", plan_layout(**terrain, postwar=True))
        failed = plan_layout(**terrain, postwar=True, prepare=True)
        self.assertEqual(failed["postwar"]["status"], "unsuitable")
        for key in ("trees", "grading"):
            self.assertFalse(failed.get("site_work", {}).get(key))


if __name__ == "__main__":
    unittest.main()
