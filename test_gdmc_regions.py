"""Checks for the region-first planning contract. Run with python -m unittest."""
from collections import Counter, deque
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree

from gdmc_maps import write_stage_maps
from gdmc_regions import distance, neighbors
from gdmc_stage2 import plan_layout, random_terrain, street_pixels


def two_banks():
    width, depth = 112, 70
    water = [[53 <= x < 60 for x in range(width)] for _ in range(depth)]
    return {
        "water_mask": water,
        "heightmap": [[60 if wet else 64 for wet in row] for row in water],
        "biome_map": [["forest" if x < 27 else "plains" for x in range(width)] for _ in range(depth)],
    }


def road_edges(roads):
    return {frozenset((a, b)) for road in roads
            for a, b in zip(road["centerline"], road["centerline"][1:])}


class RegionPlanTests(unittest.TestCase):
    def test_areas_are_connected_and_independent_of_later_road_decisions(self):
        terrain = two_banks()
        first = plan_layout(**terrain, coverage_target=40)
        expanded = plan_layout(**terrain, allow_bridge=True, coverage_target=90)
        grid = first["region_map"]
        self.assertEqual(grid, expanded["region_map"])
        self.assertEqual([r["junction"] for r in first["regions"]],
                         [r["junction"] for r in expanded["regions"]])
        self.assertTrue(any(r["status"] == "unconnected" for r in first["regions"]))
        self.assertEqual(grid[30][55], 0)
        kinds = {r["id"]: r["terrain"] for r in first["regions"]}
        self.assertEqual(kinds[grid[30][10]], "woodland")
        self.assertEqual(kinds[grid[30][51]], "waterfront")
        self.assertEqual(kinds[grid[30][85]], "plain")

        counts = Counter(n for row in grid for n in row)
        for area in first["regions"]:
            number = area["id"]
            start = area["junction"]
            seen, queue = {start}, deque([start])
            while queue:
                for x, z in neighbors(queue.popleft()):
                    if (0 <= z < len(grid) and 0 <= x < len(grid[0]) and
                            grid[z][x] == number and (x, z) not in seen):
                        seen.add((x, z))
                        queue.append((x, z))
            self.assertEqual(len(seen), area["cells"])
            self.assertEqual(len(seen), counts[number])

    def test_selected_gateways_are_built_and_local_streets_stay_inside(self):
        layout = plan_layout(**two_banks(), allow_bridge=True)
        grid = layout["region_map"]
        areas = {r["id"]: r for r in layout["regions"]}
        streets = road_edges(layout["roads"])
        gates = set()
        bridges = [link for link in layout["region_connections"] if link["kind"] == "bridge"]
        self.assertEqual(len(bridges), 1)
        self.assertEqual(bridges[0]["water_span"], 7)
        for link in layout["region_connections"]:
            a, b = link["regions"]
            path = link["centerline"]
            self.assertEqual((path[0], path[-1]), (areas[a]["junction"], areas[b]["junction"]))
            crossed = [(p, q) for p, q in zip(path, path[1:]) if grid[p[1]][p[0]] != grid[q[1]][q[0]]]
            if link["kind"] == "land":
                self.assertEqual(crossed, [tuple(link["gateways"])])
            for p, q in zip(path, path[1:]):
                self.assertEqual(distance(p, q), 1)
                self.assertIn(frozenset((p, q)), streets)
            gates.update(frozenset(pair) for pair in crossed)
        for edge in streets:
            p, q = edge
            if grid[p[1]][p[0]] != grid[q[1]][q[0]]:
                self.assertIn(edge, gates)
        self.assertTrue(all(r["junction_reachable"] for r in areas.values()))

    def test_cliff_and_ocean_remain_barriers(self):
        width, depth = 48, 30
        terrain = {"heightmap": [[63 if x < 23 else 76 for x in range(width)] for _ in range(depth)],
                   "biome_map": [["plains"] * width for _ in range(depth)]}
        layout = plan_layout(**terrain, allow_bridge=True)
        grid = layout["region_map"]
        self.assertNotEqual(grid[15][22], grid[15][23])
        self.assertTrue(any(r["status"] == "unconnected" for r in layout["regions"]))
        self.assertFalse(any(link["kind"] == "bridge" for link in layout["region_connections"]))
        ocean = plan_layout([[60] * 8 for _ in range(6)], [["ocean"] * 8 for _ in range(6)])
        self.assertEqual(ocean["regions"], [])
        self.assertEqual(ocean["region_connections"], [])
        self.assertTrue(all(n == 0 for row in ocean["region_map"] for n in row))

    def test_seed_and_three_panel_export(self):
        terrain = random_terrain(42)
        self.assertEqual(terrain, random_terrain(42))
        self.assertNotEqual(terrain["water_mask"], random_terrain(7)["water_mask"])
        terrain = two_banks()
        layout = plan_layout(**terrain, allow_bridge=True)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "plan.svg"
            write_stage_maps(path, terrain, layout, street_pixels(terrain, layout))
            drawing = ElementTree.parse(path)
            titles = [el.text for el in drawing.findall(".//{*}text")]
            for title in ("Terrain areas", "Regional connections", "Local streets and paths"):
                self.assertIn(title, titles)
            self.assertEqual(len(drawing.findall(".//{*}image")), 3)


if __name__ == "__main__":
    unittest.main()
