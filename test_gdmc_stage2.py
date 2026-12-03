"""Regression checks for the extent of the street network. Run python -m unittest."""
import tempfile
import unittest
from pathlib import Path

from gdmc_stage2 import demo_terrain, plan_layout, write_preview


class CoverageTests(unittest.TestCase):
    def test_flat_town_spreads_when_target_increases(self):
        terrain = demo_terrain("flat")
        compact = plan_layout(**terrain, coverage_target=40)
        expanded = plan_layout(**terrain, coverage_target=90)
        coverage = expanded["coverage"]
        self.assertEqual(coverage["connected_suitable_cells"], 158 * 126)
        self.assertGreaterEqual(coverage["served_percent"], 90)
        self.assertGreater(len(expanded["city_blocks"]), len(compact["city_blocks"]))
        self.assertGreater(len(expanded["plots"]), len(compact["plots"]))

        # On a level rectangle, the shortest walk to a street is Manhattan distance.
        centers = {p for road in expanded["roads"] for p in road["centerline"]}
        served = {(x + dx, z + dz) for x, z in centers for dx in range(-12, 13)
                  for dz in range(-12 + abs(dx), 13 - abs(dx))
                  if 1 <= x + dx < 159 and 1 <= z + dz < 127}
        self.assertEqual(coverage["served_cells"], len(served))

    def test_wide_river_keeps_the_other_bank_out_of_reach(self):
        width, depth = 104, 48
        water = [[41 <= x < 61 for x in range(width)] for _ in range(depth)]
        heights = [[60 if w else 65 for w in row] for row in water]
        biomes = [["river" if w else "plains" for w in row] for row in water]
        layout = plan_layout(heights, biomes, water, allow_bridge=True, coverage_target=100)
        coverage = layout["coverage"]
        self.assertEqual(coverage["connected_suitable_cells"], 41 * 46)
        self.assertEqual(coverage["map_road_suitable_cells"], (39 + 41) * 46)
        self.assertLessEqual(coverage["served_cells"], coverage["connected_suitable_cells"])
        self.assertTrue(all(road["type"] != "bridge" for road in layout["roads"]))
        self.assertTrue(all(x >= 61 for road in layout["roads"] for x, _ in road["centerline"]))

    def test_open_water_has_zero_coverage_and_a_readable_preview_header(self):
        terrain = {"heightmap": [[60] * 5 for _ in range(7)],
                   "biome_map": [["minecraft:ocean"] * 5 for _ in range(7)]}
        layout = plan_layout(**terrain)
        self.assertEqual(layout["roads"], [])
        self.assertEqual(layout["coverage"]["served_percent"], 0)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "water.png"
            write_preview(path, terrain, layout)
            self.assertTrue(path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))


if __name__ == "__main__":
    unittest.main()
