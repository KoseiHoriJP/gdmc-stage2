"""Check sea boundaries, terrain-sensitive roads and the limits passed to building placement."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from gdmc_regions import identify_sea, neighbors
from gdmc_stage2 import building_limits, footprint, plan_layout, random_terrain
from test_gdmc_regions import two_banks


class IslandTests(unittest.TestCase):
    def test_island_roads_and_landing_follow_dry_ground(self):
        terrain = random_terrain(42)
        wet, biomes = terrain["water_mask"], terrain["biome_map"]
        height = terrain["heightmap"]
        rows, cols = len(wet), len(wet[0])
        water = {(x, z) for z in range(rows) for x in range(cols) if wet[z][x]}
        sea, surrounded = identify_sea(rows, cols, water, lambda p: biomes[p[1]][p[0]])
        self.assertTrue(surrounded)
        self.assertEqual(sea, {p for p in water if biomes[p[1]][p[0]] == "ocean"})
        self.assertTrue(water - sea)  # The inland lake is freshwater.
        land = {(x, z) for z in range(rows) for x in range(cols)} - water
        stack = [land.pop()]
        while stack:
            for p in neighbors(stack.pop()):
                if p in land:
                    land.remove(p)
                    stack.append(p)
        self.assertFalse(land)

        layout = plan_layout(**terrain, allow_bridge=True)
        coverage = layout["coverage"]
        self.assertEqual(coverage["dry_land_cells"], rows * cols - len(water))
        self.assertGreaterEqual(coverage["served_dry_land_cells"], coverage["served_cells"])
        self.assertEqual(coverage["served_dry_land_percent"],
                         round(100 * coverage["served_dry_land_cells"] / coverage["dry_land_cells"], 1))
        entry = layout["destinations"]["town_entrance"]
        self.assertEqual(entry, layout["destinations"]["coastal_landing"])
        self.assertTrue(any(p in sea for p in neighbors(entry)))
        road_cells = set()
        areas = {r["id"]: r["terrain"] for r in layout["regions"]}
        for road in layout["roads"]:
            path = road["centerline"]
            self.assertTrue(all(abs(height[z][x] - height[v][u]) <= 1
                                for (x, z), (u, v) in zip(path, path[1:])))
            for p in path:
                pad = footprint(p, road["width"])
                self.assertTrue(pad.isdisjoint(sea))
                if road["width"] == 5:
                    self.assertTrue(all(areas[layout["region_map"][z][x]] == "plain" for x, z in pad))
                road_cells.update(pad)
        self.assertIn(entry, road_cells)
        self.assertIn("mountain", areas.values())
        self.assertTrue(any(p["building_limits"]["max_floors"] == 3 for p in layout["plots"]))

    def test_a_sea_channel_is_not_an_inland_bridge_site(self):
        terrain = two_banks()
        self.assertTrue(any(r["type"] == "bridge" for r in plan_layout(**terrain, allow_bridge=True)["roads"]))
        for z, row in enumerate(terrain["water_mask"]):
            for x, wet in enumerate(row):
                if wet:
                    terrain["biome_map"][z][x] = "minecraft:cold_ocean"
        layout = plan_layout(**terrain, allow_bridge=True)
        self.assertGreater(layout["landscape"]["sea_cells"], 0)
        self.assertFalse(any(r["type"] == "bridge" for r in layout["roads"]))
        self.assertFalse(layout["landscape"]["surrounded_by_sea"])

    def test_cliff_island_with_an_inland_lake_uses_an_inland_entrance(self):
        width, depth = 44, 38
        biomes = [["ocean" if min(x, z, width-1-x, depth-1-z) < 3 else
                   "lake" if 18 <= x <= 25 and 16 <= z <= 22 else "plains"
                   for x in range(width)] for z in range(depth)]
        heights = [[62 if b == "ocean" else 94 if b == "lake" else 95 for b in row] for row in biomes]
        layout = plan_layout(heights, biomes, allow_bridge=True)
        self.assertTrue(layout["landscape"]["surrounded_by_sea"])
        self.assertEqual(layout["landscape"]["entrance_kind"], "inland")
        self.assertNotIn("coastal_landing", layout["destinations"])
        self.assertTrue(layout["plots"])
        self.assertTrue(all(p["building_limits"]["max_floors"] == 1 for p in layout["plots"]))
        self.assertTrue(all(r["width"] <= 3 for r in layout["roads"]))

    def test_limits_use_the_whole_lot_and_measure_relief_relative_to_the_map(self):
        cells = footprint((2, 2), 5)
        levels, kinds, relief = dict.fromkeys(cells, 130), dict.fromkeys(cells, "plain"), dict.fromkeys(cells, 0)
        limits = building_limits(cells, levels.__getitem__, kinds, relief)
        self.assertEqual((limits["max_floors"], limits["max_height_blocks"]), (3, 12))
        corner = (4, 4)
        for terrain in ("waterfront", "woodland", "hills", "mountain"):
            kinds[corner] = terrain
            limits = building_limits(cells, levels.__getitem__, kinds, relief)
            expected = (1, 5) if terrain in ("hills", "mountain") else (2, 8)
            self.assertEqual((limits["max_floors"], limits["max_height_blocks"]), expected)
        levels[corner] += 2
        self.assertIsNone(building_limits(cells, levels.__getitem__, kinds, relief))
        levels[corner] -= 2
        relief[corner] = 12
        self.assertIsNone(building_limits(cells, levels.__getitem__, kinds, relief))
        high_plain = plan_layout([[130]*40 for _ in range(32)], [["plains"]*40 for _ in range(32)])
        self.assertTrue(high_plain["plots"])
        self.assertEqual({p["building_limits"]["max_floors"] for p in high_plain["plots"]}, {3})

    def test_a_small_mountain_patch_keeps_its_limit_inside_a_plains_district(self):
        heights = [[130] * 40 for _ in range(32)]
        # Each possible house lot contains a one-cell outcrop, too small to become a district.
        biomes = [["minecraft:stony_peaks" if x % 4 == 2 and z % 4 == 1 else "plains"
                   for x in range(40)] for z in range(32)]
        layout = plan_layout(heights, biomes)
        self.assertEqual({r["terrain"] for r in layout["regions"]}, {"plain"})
        self.assertTrue(layout["plots"])
        self.assertTrue(all(p["building_limits"]["max_floors"] == 1 for p in layout["plots"]))

    def test_saved_generated_input_reproduces_the_layout(self):
        script = Path(__file__).with_name("gdmc_stage2.py")
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            terrain, layout, replay = (folder / name for name in ("terrain.json", "layout.json", "replay.json"))
            subprocess.run([sys.executable, script, "--demo", "--save-terrain", terrain,
                            "--output", layout], check=True, capture_output=True)
            subprocess.run([sys.executable, script, terrain, "--output", replay], check=True, capture_output=True)
            self.assertEqual(json.loads(layout.read_text()), json.loads(replay.read_text()))


if __name__ == "__main__":
    unittest.main()
