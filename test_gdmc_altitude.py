"""Elevation, access and regional trip regressions. Run with python -m unittest."""
from collections import deque
import unittest

from gdmc_mountains import survey_benches
from gdmc_regions import centerline_edges, choose_shortcuts, neighbors, regional_metrics
from gdmc_stage2 import area, footprint, plan_layout, straight_line


def plateau(ramp_half_width):
    width, depth = 108, 72
    def height(x, z):
        if 77 <= x < 102 and 18 <= z <= 53:
            return 90
        if 25 <= x < 77 and abs(z - 35) <= ramp_half_width:
            return 64 + (x - 25) // 2
        return 64
    return {"heightmap": [[height(x, z) for x in range(width)] for z in range(depth)],
            "biome_map": [["plains"] * width for _ in range(depth)]}


class AltitudeTests(unittest.TestCase):
    def test_same_plateau_with_a_road_a_trail_and_an_impassable_cliff(self):
        for half_width, expected in ((4, "road"), (0, "trail"), (-1, None)):
            with self.subTest(half_width=half_width):
                terrain = plateau(half_width)
                layout = plan_layout(**terrain)
                self.assertGreaterEqual(layout["mountain_benches_surveyed"], 1)
                sites = layout["mountain_sites"]
                self.assertTrue(all(s["elevation_range_y"][0] >= 72 for s in sites))
                on_top = [s for s in sites if s["elevation_range_y"] == [90, 90]]
                if expected is None:
                    self.assertFalse(on_top)
                    continue
                self.assertEqual(len(on_top), 1)
                site = on_top[0]
                self.assertEqual(site["access_mode"], expected)
                self.assertEqual(site["blocks_above_reference"], 26)
                self.assertEqual(layout["regions"][site["region"]-1]["access"], expected)
                plot = layout["plots"][site["plot_id"]-1]
                self.assertEqual(plot["building_limits"]["max_height_blocks"], 5)
                levels = terrain["heightmap"]
                height = lambda p: levels[p[1]][p[0]]
                self.assertEqual(site["profile_y"], [height(p) for p in site["centerline"]])
                self.assertTrue(all(abs(a-b) <= 1 for a, b in zip(site["profile_y"], site["profile_y"][1:])))
                self.assertEqual(site["length_blocks"], len(site["profile_y"])-1)
                # Independently walk the exact road and trail tiles back from the town entrance.
                paved = {q for road in layout["roads"] for p in road["centerline"]
                         for q in footprint(p, road["width"])}
                start = layout["destinations"]["town_entrance"]
                seen, queue = {start}, deque([start])
                while queue:
                    p = queue.popleft()
                    for q in neighbors(p):
                        if q in paved and q not in seen and abs(height(q)-height(p)) <= 1:
                            seen.add(q)
                            queue.append(q)
                self.assertIn(plot["road_access"], seen)
                (x, z), _, (right, bottom), _ = plot["polygon"]
                self.assertEqual((right-x)*(bottom-z), 30)
                self.assertTrue(area(x, z, right-x, bottom-z).isdisjoint(paved))

    def test_distinct_terraces_are_surveyed_and_a_tiny_ledge_is_skipped(self):
        land = area(0, 0, 42, 20)
        left, right = area(3, 4, 9, 10), area(22, 4, 11, 10)
        ledge = area(16, 4, 3, 3)
        heights = {p: 100 if p in left or p in right or p in ledge else 72 for p in land}
        groups = survey_benches(land, left | right | ledge, heights.__getitem__)
        self.assertEqual(len(groups), 2)
        for group in groups:
            for x, z, w, d, low, high in group:
                self.assertIn((w, d), ((5, 6), (6, 5)))
                self.assertEqual((low, high), (100, 100))
                self.assertTrue(area(x-1, z-1, w+2, d+2) <= (left | right))

    def test_shortcut_budget_favors_the_biggest_network_saving(self):
        hubs = [(0, 0), (0, 1), (0, 7), (8, 7), (8, 1), (8, 0)]
        trunk = (straight_line((0, 0), (0, 10)) + straight_line((0, 10), (8, 10))[1:]
                 + straight_line((8, 10), (8, 0))[1:])
        for budget, expected in ((0, None), (7, None), (8, 1)):
            links = [{"role": "backbone", "centerline": trunk}]
            choices = [{"role": "shortcut", "centerline": straight_line((0, z), (8, z))} for z in (7, 1)]
            choose_shortcuts(links, choices, hubs, lambda p: 64, {}, budget)
            metrics = regional_metrics(links, hubs)
            self.assertEqual(metrics["junction_pairs"], 15)
            self.assertLessEqual(len(centerline_edges(links))-len(trunk)+1, budget)
            if expected is None:
                self.assertEqual(len(links), 1)
            else:
                self.assertEqual(links[1]["centerline"][0], (0, expected))
                self.assertLess(metrics["mean_trip_blocks"], metrics["backbone_mean_trip_blocks"])
                self.assertEqual(links[1]["added_steps"], 8)


if __name__ == "__main__":
    unittest.main()
