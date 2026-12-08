"""Regression tests for routing by grade throughout a map, including lowland districts."""
import gzip
import json
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree

from gdmc_maps import write_stage_maps
from gdmc_regions import choose_shortcuts, gateway_candidates, regional_metrics
from gdmc_routing import cost_field, edge_key, elevation_profile, path_cost, route, survey_edges
from gdmc_stage2 import area, footprint, nearest_streets, plan_layout, straight_line, street_pixels
from test_gdmc_regions import two_banks


class ElevationRoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        example = Path(__file__).parent / "examples" / "lowland_terrace.json.gz"
        with gzip.open(example, "rt", encoding="utf-8") as source:
            cls.terrain = json.load(source)
        cls.start, cls.goal = (4, 15), (32, 15)
        cls.layout = plan_layout(**cls.terrain, coverage_target=35, route_between=(cls.start, cls.goal))

    def height(self, p):
        return self.terrain["heightmap"][p[1]][p[0]]

    def test_longer_gentle_road_is_the_cheapest_clear_alignment(self):
        self.assertEqual([r["terrain"] for r in self.layout["regions"]], ["plain"])
        road = self.layout["requested_road"]
        self.assertEqual(road["status"], "found")
        self.assertEqual((road["length_blocks"], road["cost"]), (42, 66))
        self.assertEqual((road["centerline"][0], road["centerline"][-1]), (self.start, self.goal))
        direct = straight_line(self.start, self.goal)
        levels = self.terrain["heightmap"]
        land = area(0, 0, len(levels[0]), len(levels))
        plots = set()
        for plot in self.layout["plots"]:
            (x, z), _, (right, bottom), _ = plot["polygon"]
            plots.update(area(x, z, right-x, bottom-z))
        clear = land - plots
        allowed = {p for p in land if footprint(p, 3) <= clear
                   and all(abs(self.height(q)-self.height(p)) <= 1 for q in footprint(p, 3))}
        self.assertTrue(set(direct + road["centerline"]) <= allowed)
        weights, _ = survey_edges(land, self.height)
        costs, _, _ = cost_field([self.start], allowed, weights, targets={self.goal})
        self.assertEqual(road["cost"], costs[self.goal])
        self.assertEqual((len(direct)-1, path_cost(direct, weights)), (28, 92))
        for path, max_change in ((direct, 4), (road["centerline"], 1)):
            profile = elevation_profile(path, self.height)
            self.assertEqual((profile["ascent_blocks"], profile["descent_blocks"]), (4, 0))
            self.assertEqual((profile["grade_window_steps"], profile["max_window_rise_blocks"]), (4, max_change))
        self.assertEqual(road["elevation"], elevation_profile(road["centerline"], self.height))
        self.assertEqual({k: v for k, v in self.layout.items() if k != "requested_road"},
                         plan_layout(**self.terrain, coverage_target=35))

    def test_height_shift_direction_and_walking_tolerance(self):
        land = area(0, 0, 38, 25)
        roads, feet = survey_edges(land, self.height)
        self.assertEqual((roads, feet), survey_edges(land, lambda p: 80 + self.height(p)))
        steep = edge_key((12, 15), (13, 15))
        gentle = edge_key((11, 8), (12, 8))
        self.assertGreater(roads[steep], roads[gentle])
        self.assertLess(feet[steep], roads[steep])
        _, forward = route(self.start, self.goal, land, self.height, weights=roads)
        _, backward = route(self.goal, self.start, land, self.height, weights=roads)
        self.assertEqual(forward, backward)
        # A level roadway crossing a hillside still needs room across its width.
        hillside = lambda p: 64 + p[1]
        cross_road, footpath = survey_edges(land, hillside)
        across = edge_key((8, 7), (9, 7))
        self.assertGreater(cross_road[across], footpath[across])

    def test_boundary_and_collector_follow_the_gentle_approach(self):
        land = area(0, 0, 38, 25)
        weights, _ = survey_edges(land, self.height)
        west = {p for p in land if p[0] < 16}
        gates, _, _ = gateway_candidates({1: west, 2: land-west}, {1: self.start, 2: self.goal}, weights)
        cost, _, _, left, right = gates[0]
        self.assertEqual(cost, 66)
        self.assertEqual((left, right), ((15, 8), (16, 8)))
        # The street six level steps away beats the one four uphill steps away.
        nearest = nearest_streets({(14, 15), (10, 21)}, land, lambda p: 1, weights)
        self.assertEqual(nearest[10, 15], (10, 21))

    def test_one_lowland_bump_changes_the_best_regional_shortcut(self):
        hubs = [(0, 0), (0, 1), (0, 7), (8, 7), (8, 1), (8, 0)]
        trunk = (straight_line((0, 0), (0, 10)) + straight_line((0, 10), (8, 10))[1:]
                 + straight_line((8, 10), (8, 0))[1:])
        for bump, row in ((False, 1), (True, 3)):
            with self.subTest(bump=bump):
                height = lambda p: 64 + int(bump and p == (4, 1))
                weights, _ = survey_edges(area(0, 0, 9, 11), height)
                links = [{"role": "backbone", "centerline": trunk}]
                choices = [{"role": "shortcut", "centerline": straight_line((0, z), (8, z))} for z in (1, 3)]
                choose_shortcuts(links, choices, hubs, height, {}, 8, construction=weights, travel=weights)
                self.assertEqual(links[1]["centerline"][0], (0, row))
                self.assertGreater(links[1]["travel_cost_saved"], links[1]["construction_cost"])
                metrics = regional_metrics(links, hubs, weights)
                self.assertLess(metrics["mean_trip_cost"], metrics["backbone_mean_trip_cost"])

    def test_requested_route_only_crosses_water_on_an_approved_deck(self):
        terrain = two_banks()
        ends = ((50, 34), (62, 34))
        without = plan_layout(**terrain, route_between=ends)
        self.assertEqual(without["requested_road"]["status"], "unreachable")
        with_bridge = plan_layout(**terrain, allow_bridge=True, route_between=ends)
        road = with_bridge["requested_road"]
        self.assertEqual(road["status"], "found")
        deck = next(link for link in with_bridge["region_connections"] if link["kind"] == "bridge")
        wet = terrain["water_mask"]
        self.assertEqual([p for p in road["centerline"] if wet[p[1]][p[0]]],
                         [p for p in deck["deck"] if wet[p[1]][p[0]]])
        raw = terrain["heightmap"]
        for segment in [road, *with_bridge["roads"], *with_bridge["region_connections"]]:
            expected = [deck["deck_y"] if wet[z][x] else raw[z][x] for x, z in segment["centerline"]]
            self.assertEqual(segment["elevation"]["surface_y"], expected)

    def test_unusable_points_and_a_zero_length_trip(self):
        single = plan_layout([[64]*5 for _ in range(5)], [["plains"]*5 for _ in range(5)],
                             route_between=((2, 2), (2, 2)))["requested_road"]
        self.assertEqual((single["status"], single["cost"], single["centerline"]), ("found", 0, [(2, 2)]))
        self.assertEqual(single["elevation"]["max_window_rise_blocks"], 0)
        ocean = plan_layout([[60]*5 for _ in range(5)], [["ocean"]*5 for _ in range(5)],
                            route_between=((-1, 2), (2, 2)))["requested_road"]
        self.assertEqual((ocean["status"], ocean["blocked_endpoints"]), ("unsuitable_endpoint", ["start", "goal"]))
        door = self.layout["plots"][0]["entrance"]
        blocked = plan_layout(**self.terrain, coverage_target=35, route_between=(door, self.goal))["requested_road"]
        self.assertEqual(blocked["blocked_endpoints"], ["start"])

    def test_requested_alignment_and_profile_are_visible_on_the_export(self):
        with tempfile.TemporaryDirectory() as folder:
            drawing = Path(folder) / "grades.svg"
            write_stage_maps(drawing, self.terrain, self.layout, street_pixels(self.terrain, self.layout))
            texts = [el.text for el in ElementTree.parse(drawing).findall(".//{*}text")]
            for label in ("Requested road A to B", "A", "B"):
                self.assertIn(label, texts)


if __name__ == "__main__":
    unittest.main()
