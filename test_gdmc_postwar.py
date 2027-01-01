"""End-to-end checks on reserved areas, the paved raster and lab preview."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import gdmc_lab
from gdmc_postwar import FARM_PLOTS, LAYERS, frontage, open_field, score_land, sightline, split_front
from gdmc_regions import area, walk_distances
from gdmc_routing import DIRECTIONS, distance, neighbors
from gdmc_stage2 import demo_terrain, footprint, plan_layout, random_terrain, street_pixels


def pad_of(polygon):
    (x, z), _, (end, bottom), _ = polygon
    return area(x, z, end-x, bottom-z)


def terrain_with_bank(width=120, depth=72):
    heights, water, biomes = [], [], []
    for z in range(depth):
        heights.append([63 if x < 6 else 66 + min(10, max(0, (x-42)//4)) for x in range(width)])
        water.append([x < 6 for x in range(width)])
        biomes.append(["river" if x < 6 else "plains" for x in range(width)])
    return {"heightmap": heights, "water_mask": water, "biome_map": biomes}


class PostwarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.terrain = demo_terrain("valley")
        cls.scores = {}
        cls.layout = plan_layout(**cls.terrain, postwar=True, score_maps=cls.scores)

    def check_network(self, terrain, layout):
        plan = layout["postwar"]
        self.assertEqual(plan["status"], "planned", plan)
        self.assertEqual(len(layout["region_connections"]), 1)
        self.assertEqual(layout["regional_metrics"]["built_steps"], plan["grain_road_steps"])
        self.assertEqual(layout["regional_metrics"]["junction_pairs"], 1)
        self.assertEqual(layout["regional_metrics"]["mean_trip_cost"], plan["grain_road_cost"])
        self.assertEqual(sum(r["purpose"] == "grain_road" for r in layout["roads"]), 1)
        hmap = terrain["heightmap"]
        water, blocked = terrain["water_mask"], terrain.get("blocked_mask")
        height = lambda p: hmap[p[1]][p[0]]
        paved, carts, reserved = set(), set(), set()
        for road in layout["roads"]:
            path = road["centerline"]
            for p, q in zip(path, path[1:]):
                self.assertEqual(distance(p, q), 1)
                self.assertLessEqual(abs(height(p)-height(q)), 1)
            for p in path:
                if road["width"] > 1:
                    carts.add(p)
                for x, z in footprint(p, road["width"]):
                    self.assertTrue(0 <= x < len(hmap[0]) and 0 <= z < len(hmap))
                    self.assertFalse(water[z][x] or (blocked and blocked[z][x]))
                    self.assertLessEqual(abs(height((x, z))-height(p)), 1)
                    paved.add((x, z))
        start, gate = plan["village"], plan["citadel"]
        self.assertGreaterEqual(height(gate), height(start)+4)
        self.assertEqual(layout["roads"][0]["centerline"][0], start)
        self.assertEqual(layout["roads"][0]["centerline"][-1], gate)
        self.assertEqual(len(plan["checkpoint"]), 3)
        self.assertTrue(set(plan["checkpoint"]) <= paved)
        open_network = walk_distances(start, paved, height)
        closed = paved - set(plan["checkpoint"])
        village, citadel = walk_distances(start, closed, height), walk_distances(gate, closed, height)
        self.assertNotIn(gate, village)
        self.assertTrue(set(village).isdisjoint(citadel))
        roles = {p["type"]: p for p in layout["plots"]}
        self.assertTrue({"barn", "gatehouse", "market", "granary", "keep", "landing", "house",
                         "watchtower", "wheat_field", "ruins"} <= roles.keys())
        self.assertIsNone(roles["ruins"]["road_access"])
        farm = roles["wheat_field"]["road_access"]
        self.assertIn(roles["granary"]["road_access"], walk_distances(farm, carts, height))
        for plot in layout["plots"]:
            (x, z), _, (end, bottom), _ = plot["polygon"]
            pad = area(x, z, end-x, bottom-z)
            self.assertFalse(pad & (reserved | paved))
            self.assertIn(plot["entrance"], pad)
            self.assertTrue(all(not water[j][i] and not (blocked and blocked[j][i]) for i, j in pad))
            self.assertLessEqual(max(map(height, pad))-min(map(height, pad)), 2)
            reserved.update(pad)
            if plot["type"] == "ruins":
                continue
            access = plot["road_access"]
            self.assertIn(access, open_network)
            self.assertTrue(any(distance(plot["entrance"], p) == 1 and
                                abs(height(plot["entrance"])-height(p)) <= 1 for p in open_network))
            if plot["zone"] == "village":
                self.assertIn(access, village)
                self.assertLessEqual(plot["building_limits"]["max_floors"], 1)
            elif plot["zone"] == "citadel":
                self.assertIn(access, citadel)
                self.assertNotIn(plot["type"], FARM_PLOTS)
        return roles

    def test_automatic_sites_and_single_pass(self):
        roles = self.check_network(self.terrain, self.layout)
        self.assertNotIn("watermill", roles)
        self.assertEqual(set(self.scores), set(LAYERS))
        for layer in self.scores.values():
            self.assertTrue(layer)
            self.assertTrue(all(0 <= v <= 100 for v in layer.values()))
        hmap = self.terrain["heightmap"]
        walkable = {(x, z) for z, row in enumerate(self.terrain["water_mask"])
                    for x, wet in enumerate(row) if not wet}
        self.assertTrue(sightline(roles["watchtower"]["entrance"], self.layout["postwar"]["checkpoint"][1],
                                  lambda p: hmap[p[1]][p[0]], walkable))

    def test_frontages_in_all_four_directions(self):
        for direction in DIRECTIONS:
            door, polygon, pad = frontage((20, 20), direction, 3, (5, 8))
            front, garden = map(pad_of, split_front(polygon, direction, 5))
            self.assertIn(door, front)
            self.assertEqual((len(front), len(garden)), (25, 15))
            self.assertEqual(front | garden, pad)
            for size in ((12, 17), (10, 14), (8, 10)):
                door, polygon, pad = frontage((20, 20), direction, 3, size)
                headland, strips = open_field(polygon, direction)
                turning = pad_of(headland)
                self.assertIn(door, turning)
                self.assertEqual(len(turning), 2 * size[0])
                covered = turning.copy()
                for strip in strips:
                    crop = pad_of(strip)
                    self.assertTrue(crop.isdisjoint(covered))
                    self.assertTrue(any(q in turning for p in crop for q in neighbors(p)))
                    covered.update(crop)
                self.assertEqual(covered, pad)

    def test_land_use_changes_with_height_and_biome(self):
        land = area(1, 0, 20, 1)
        relief = dict.fromkeys(land, 0)
        def height(p):
            return 63 if p[0] == 0 else 64 if p[0] <= 6 else 66
        def biome(p):
            return {0: "river", 10: "forest", 11: "desert"}.get(p[0], "plains")
        scores, _, _ = score_land(land, land, {(0, 0)}, height, biome, relief)
        self.assertIn((5, 0), scores["meadow"])
        for layer in ("farmland", "housing", "pasture"):
            self.assertNotIn((5, 0), scores[layer])
            self.assertIn((9, 0), scores[layer])
        for layer in ("farmland", "pasture", "meadow"):
            self.assertNotIn((10, 0), scores[layer])
            self.assertNotIn((11, 0), scores[layer])
        self.assertNotIn((9, 0), scores["meadow"])

    def test_village_fields_crofts_and_stock_access(self):
        plots, roads = self.layout["plots"], self.layout["roads"]
        roles = {p["type"]: p for p in plots}
        self.assertTrue(FARM_PLOTS <= roles.keys())
        self.assertLessEqual(roles["meadow"]["height_above_water"][1], 1)
        field = roles["wheat_field"]
        self.assertGreater(field["height_above_water"][0], 1)
        self.assertIn(field["entrance"], pad_of(field["headland"]))
        self.assertGreater(len(field["strips"]), 1)
        for role in FARM_PLOTS:
            p = roles[role]
            self.assertEqual(p["zone"], "village")
            self.assertEqual(p["building_limits"]["max_floors"], 0)
            values = [self.scores[p["suitability_layer"]][q] for q in pad_of(p["polygon"])]
            self.assertGreaterEqual(min(values), 30)
            self.assertEqual(p["suitability"], round(sum(values)/len(values)))
        for house in (p for p in plots if p["type"] == "house" and p["zone"] == "village"):
            front, garden = pad_of(house["house_site"]), pad_of(house["croft"])
            self.assertIn(house["entrance"], front)
            self.assertFalse(front & garden)
            self.assertEqual(front | garden, pad_of(house["polygon"]))
            self.assertGreater(house["height_above_water"][0], 1)
        pasture, pen = roles["pasture"], roles["pen"]
        self.assertEqual(pasture["pen_id"], pen["id"])
        drove = next(r for r in roads if r["purpose"] == "pasture")
        self.assertEqual(drove["width"], 1)
        self.assertEqual(drove["centerline"][0], pen["road_access"])
        self.assertEqual(drove["centerline"][-1], pasture["road_access"])
        main = {q for p in roads[0]["centerline"] for q in footprint(p, 3)}
        for road in roads:
            if road["purpose"] in ("pen", "pasture"):
                stock = {q for p in road["centerline"] for q in footprint(p, road["width"])}
                self.assertFalse(stock & (main | pad_of(field["polygon"])))
        pixels = street_pixels(self.terrain, self.layout)
        colors = {pixels[z][x] for x, z in pad_of(field["polygon"])}
        self.assertEqual(len(colors), 3)

    def test_lake_island_uses_freshwater(self):
        terrain = random_terrain(42)
        layout = plan_layout(**terrain, postwar=True)
        roles = self.check_network(terrain, layout)
        (x, z), _, (end, bottom), _ = roles["landing"]["polygon"]
        self.assertNotIn("meadow", roles)
        self.assertIn("meadow", layout["postwar"]["omitted"])
        biomes = terrain["biome_map"]
        self.assertTrue(any(biomes[j][i] == "lake" for i,j in area(x-1, z-1, end-x+2, bottom-z+2)))

    def test_infeasible_sites_leave_no_partial_roads(self):
        coast = terrain_with_bank()
        for row in coast["biome_map"]:
            row[:] = ["ocean" if v == "river" else v for v in row]
        for terrain in (demo_terrain("flat"), demo_terrain("river"), coast):
            layout = plan_layout(**terrain, postwar=True)
            self.assertEqual(layout["postwar"]["status"], "unsuitable")
            self.assertTrue(layout["postwar"]["reason"])
            self.assertEqual(layout["roads"], [])
            self.assertEqual(layout["plots"], [])

    def test_barrier_and_invalid_options(self):
        terrain = terrain_with_bank()
        terrain["blocked_mask"] = [[x == 42 for x in range(120)] for _ in range(72)]
        plan = plan_layout(**terrain, postwar=True)
        self.assertEqual(plan["postwar"]["status"], "unsuitable")
        self.assertFalse(plan["roads"])
        for options in (dict(allow_bridge=True), dict(route_between=((1, 1), (2, 2))),
                        dict(shortcut_budget=1), dict(blocked_mask=[[True]])):
            with self.assertRaises(ValueError):
                plan_layout(**demo_terrain("flat"), postwar=True, **options)

    def test_lab_avoids_blocked_headroom_and_never_writes_during_preview(self):
        terrain = terrain_with_bank()
        terrain["origin_xz"] = [-42, 11]
        box = gdmc_lab.Area(-42, 11, 120, 72, -64, 319)
        air = "minecraft:air"
        columns = {(x, z): ("minecraft:water" if x < 6 else "minecraft:grass_block", air, air)
                   for z in range(box.depth) for x in range(box.width)}
        for z in range(28, 52):
            columns[61,z] = ("minecraft:stone", air, "minecraft:oak_log")
        with tempfile.TemporaryDirectory() as directory, patch.object(gdmc_lab, "OUTPUT", Path(directory)), \
                patch.object(gdmc_lab, "request") as remote:
            work = gdmc_lab.preview(box, terrain, columns, postwar=True)
            remote.assert_not_called()
            layout = json.loads((Path(directory)/"lab_layout.json").read_text())
            self.assertEqual(layout["postwar"]["status"], "planned", layout["postwar"])
            self.assertFalse(layout["skipped_road_cells"])
            self.assertEqual(layout["origin_xz"], [-42, 11])
            saved = json.loads((Path(directory)/"lab_terrain.json").read_text())
            self.assertTrue(saved["blocked_mask"][28][61])
            html = (Path(directory)/"lab_sites.html").read_text()
            self.assertNotIn("__POSTWAR_PLAN__", html)
            self.assertIn("data:image/png;base64,", html)
            self.assertTrue(work)
            for (x, z), block in work.items():
                self.assertEqual((block["x"], block["z"]), (x-42, z+11))
                self.assertFalse(saved["blocked_mask"][z][x] or saved["water_mask"][z][x])


if __name__ == "__main__":
    unittest.main()
