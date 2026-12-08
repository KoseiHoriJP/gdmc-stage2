"""Verify that the whole-map export represents the same roads as the generated settlement."""
from html.parser import HTMLParser
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from gdmc_regions import centerline_edges
from gdmc_road_map import grade_runs, road_map_data
from gdmc_routing import edge_key
from gdmc_stage2 import plan_layout
from test_gdmc_regions import two_banks


class MapDocument(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_data = False
        self.source = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.in_data = dict(attrs).get("id") == "mapData"

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_data = False

    def handle_data(self, data):
        if self.in_data:
            self.source.append(data)


class RoadMapTests(unittest.TestCase):
    def test_grade_colors_are_local_and_direction_independent(self):
        for profile in ([], [87]):
            self.assertEqual(grade_runs(profile), [])
        self.assertEqual(grade_runs([65, 65, 65]), [[0, 2, 0]])
        self.assertEqual(grade_runs([63, 64]), [[0, 1, 1]])
        self.assertEqual(grade_runs([65, 66, 67, 66, 65]), [[0, 4, 2]])
        profile = [0]*5 + [1]*5 + [2, 3, 4, 5] + [5]*5
        def expand(levels):
            return [grade for a, b, grade in grade_runs(levels) for _ in range(a, b)]
        grades = expand(profile)
        self.assertEqual(set(grades), {0, 1, 2})
        self.assertEqual(grades, expand(profile[::-1])[::-1])
        self.assertEqual(len(grades), len(profile)-1)

    def test_every_built_segment_and_bridge_surface_is_preserved(self):
        terrain = two_banks()
        layout = plan_layout(**terrain, allow_bridge=True, route_between=((50, 34), (62, 34)))
        self.assertEqual(layout["requested_road"]["status"], "found")
        data = road_map_data(terrain, layout)
        nodes = data["nodes"]
        self.assertEqual(len(data["roads"]), len(layout["roads"]))
        for shown, built in zip(data["roads"], layout["roads"]):
            self.assertEqual([tuple(nodes[i][:2]) for i in shown["line"]], built["centerline"])
            self.assertEqual([nodes[i][2] for i in shown["line"]], built["elevation"]["surface_y"])
        weights = {edge_key(tuple(nodes[i][:2]), tuple(nodes[j][:2])): cost for i, j, cost in data["edges"]}
        expected = centerline_edges(r for r in layout["roads"] if r["width"] > 1)
        self.assertEqual(set(weights), expected)
        bridge = next(r for r in layout["roads"] if r["type"] == "bridge")
        for edge in centerline_edges([bridge]):
            self.assertEqual(weights[edge], 1)
        for h in data["hubs"]:
            self.assertTrue(layout["regions"][h["region"] - 1]["junction_reachable"])

    def test_initial_trip_stays_on_one_connected_network(self):
        width, depth = 25, 6
        grid = [[1 if x < 9 else 2 if x < 15 else 3 for x in range(width)] for _ in range(depth)]
        roads = [{"type": "side_street", "width": 3, "centerline": [(x, 2) for x in xs]}
                 for xs in (range(2, 14), range(18, 23))]
        hubs = [{"id": n, "name": "Plains " + str(n), "junction": (x, 2), "junction_reachable": True}
                for n, x in enumerate((2, 13, 22), 1)]
        layout = {"region_map": grid, "regions": hubs, "roads": roads, "landscape": {"surrounded_by_sea": False}}
        data = road_map_data({"heightmap": [[64]*width for _ in range(depth)]}, layout)
        self.assertEqual([data["nodes"][i][0] for i in data["previewPairs"][0]], [2, 13])
        a, b, c = [h["group"] for h in data["hubs"]]
        self.assertEqual(a, b)
        self.assertNotEqual(b, c)

    def test_water_only_and_single_region_exports(self):
        for biome, expected in (("ocean", 0), ("plains", 1)):
            terrain = {"heightmap": [[65]*30 for _ in range(24)], "biome_map": [[biome]*30 for _ in range(24)]}
            data = road_map_data(terrain, plan_layout(**terrain))
            self.assertEqual(len(data["hubs"]), expected)
            self.assertEqual(data["previewPairs"], [])
            self.assertEqual(bool(data["roads"]), bool(expected))
            self.assertTrue(data["terrainImage"].startswith("data:image/png;base64,"))

    def test_cli_export_preserves_layout_and_contains_no_external_assets(self):
        root = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            cli = [sys.executable, str(root / "gdmc_stage2.py"), str(root / "examples/lowland_terrace.json.gz"),
                   "--coverage", "35", "--output", str(folder / "layout.json")]
            subprocess.run(cli, check=True, capture_output=True)
            original = (folder / "layout.json").read_bytes()
            output = folder / "roads.html"
            subprocess.run(cli + ["--road-map", str(output)], check=True, capture_output=True)
            self.assertEqual(original, (folder / "layout.json").read_bytes())
            html = output.read_text(encoding="utf-8")
            parser = MapDocument()
            parser.feed(html)
            data = json.loads("".join(parser.source))
            self.assertEqual((data["width"], data["depth"]), (86, 72))
            self.assertEqual(len(data["roads"]), len(json.loads(original)["roads"]))
            self.assertNotIn("__ROAD_MAP_DATA__", html)
            self.assertNotIn("<script src=", html)
            fail = subprocess.run(cli + ["--road-map", str(folder / "layout.json")], capture_output=True)
            self.assertNotEqual(fail.returncode, 0)
            self.assertEqual(original, (folder / "layout.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
