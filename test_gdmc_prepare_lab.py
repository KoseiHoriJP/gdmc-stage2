"""Minecraft protocol checks on a small in-memory world. No live server required."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import gdmc_lab as lab
from gdmc_prepare_lab import AIR, DIRT, Inspector, place
from test_gdmc_postwar import terrain_with_bank

GRASS = "minecraft:grass_block"
LOG = "minecraft:oak_log"
LEAF = "minecraft:oak_leaves"


class World:
    def __init__(self, terrain):
        self.terrain = terrain
        self.heights = terrain["heightmap"]
        self.box = lab.Area(-33, 37, len(self.heights[0]), len(self.heights), -64, 319)
        terrain["origin_xz"] = [self.box.x, self.box.z]
        self.blocks, self.writes = {}, []

    def at(self, x, y, z):
        h = self.heights[z][x]
        surface = "minecraft:water" if self.terrain["water_mask"][z][x] else GRASS
        default = DIRT if y < h else surface if y == h else AIR
        return self.blocks.get((x, y, z), (default, {}))

    def columns(self):
        return {(x, z): tuple(self.at(x, y+j, z)[0] for j in range(3))
                for z, row in enumerate(self.heights) for x, y in enumerate(row)}

    def tree(self, x, z):
        y = self.heights[z][x]
        for j in range(1, 5):
            self.blocks[x, y+j, z] = (LOG, {"axis": "y"})
        for i in (-1, 0, 1):
            for k in (-1, 0, 1):
                self.blocks[x+i, y+5, z+k] = (LEAF, {"persistent": "false"})

    def request(self, endpoint, placements=None, **params):
        assert endpoint == "/blocks" and params["withinBuildArea"] == "true"
        box = self.box
        if placements is not None:
            assert params["spawnDrops"] == "false" and len(placements) <= 512
            self.writes.append(placements)
            for r in placements:
                x, y, z = r["x"]-box.x, r["y"], r["z"]-box.z
                assert 0 <= x < box.width and 0 <= z < box.depth and box.bottom <= y <= box.top
                self.blocks[x, y, z] = (r["id"], {})
            return [{"status": 1} for _ in placements]
        assert params["includeState"] == "true"
        out = []
        for x in range(params["x"], params["x"]+params["dx"]):
            for z in range(params["z"], params["z"]+params["dz"]):
                for y in range(params["y"], params["y"]+params["dy"]):
                    name, state = self.at(x-box.x, y, z-box.z)
                    out.append(dict(x=x, y=y, z=z, id=name, state=state))
        return out

    def inspect(self):
        return Inspector(self.box, self.terrain, self.columns(), self.request, lab.GROUND, lab.HEADROOM)


class LabSiteWorkTests(unittest.TestCase):
    def setUp(self):
        self.w = World(terrain_with_bank(18, 11))
        self.w.tree(8, 4)
        self.w.tree(14, 4)
        self.layout = dict(plots=[dict(type="house", polygon=[(8, 4), (11, 4), (11, 6), (8, 6)])],
                           site_work=dict(trees=[[8, 4]], grading=[[9, 4, 66, 65], [10, 4, 66, 67]]))

    def test_remove_only_selected_stem_and_apply_grade_and_paving(self):
        self.w.blocks[8, 67, 5] = (LEAF, {"persistent": "false"})
        inspector = self.w.inspect()
        self.assertTrue(inspector.clearable(8, 5))
        self.assertEqual(set(inspector.stems), {(8, 4), (14, 4)})
        work = inspector.plan(self.layout, {(7, 4): dict(y=66, id="minecraft:stone_bricks")})
        self.assertFalse(self.w.writes)
        place(self.w.box, work, self.w.request, lambda: self.w.box)
        for y in range(67, 71):
            self.assertEqual(self.w.at(8, y, 4)[0], AIR)
            self.assertEqual(self.w.at(14, y, 4)[0], LOG)
        self.assertEqual(self.w.at(8, 67, 5)[0], AIR)
        self.assertEqual(self.w.at(9, 66, 4)[0], AIR)
        self.assertEqual(self.w.at(10, 67, 4)[0], DIRT)
        self.assertEqual(self.w.at(7, 66, 4)[0], "minecraft:stone_bricks")
        self.assertEqual(len(self.layout["site_work"]["changes"]), len(work.changes))

    def test_uncertain_trees_and_structures_are_protected(self):
        for pos, block in [((8, 69, 4), (LOG, {"axis": "x"})), ((9, 70, 4), (LOG, {"axis": "y"})),
                           ((7, 70, 4), ("minecraft:bee_nest", {})), ((8, 71, 4), (LEAF, {})),
                           ((8, 71, 4), (LEAF, {"persistent": "true"})),
                           ((9, 67, 4), ("minecraft:oak_planks", {}))]:
            with self.subTest(block=block), patch.dict(self.w.blocks, {pos: block}):
                self.assertFalse(self.w.inspect().clearable(8, 4))
        self.assertFalse(self.w.writes)

    def test_hollow_and_blocked_fill_do_not_pave(self):
        for pos, block in [((9, 65, 4), (AIR, {})), ((10, 69, 4), ("minecraft:barrel", {}))]:
            with patch.dict(self.w.blocks, {pos: block}), self.assertRaises(RuntimeError):
                self.w.inspect().plan(self.layout, {})
        self.assertFalse(self.w.writes)

    def test_changed_tree_aborts_before_first_write(self):
        work = self.w.inspect().plan(self.layout, {})
        self.w.blocks[8, 70, 4] = ("minecraft:barrel", {})
        with self.assertRaisesRegex(RuntimeError, "changed"):
            place(self.w.box, work, self.w.request, lambda: self.w.box)
        self.assertFalse(self.w.writes)

    def test_lab_preview_then_build_in_simulated_world(self):
        w = World(terrain_with_bank())
        for x in range(9, 116, 7):
            for z in range(3, 70, 7):
                w.tree(x, z)
        columns = w.columns()
        with TemporaryDirectory() as tmp, patch.object(lab, "OUTPUT", Path(tmp)), \
                patch.object(lab, "request", w.request), patch.object(lab, "build_area", lambda: w.box), \
                patch.object(lab, "read_heights", lambda area: w.heights):
            work = lab.preview(w.box, w.terrain, columns, postwar=True, prepare=True)
            self.assertFalse(w.writes)
            layout = json.loads((Path(tmp)/"lab_layout.json").read_text())
            self.assertEqual(layout["postwar"]["status"], "planned")
            self.assertTrue(layout["site_work"]["trees"])
            self.assertFalse(layout["skipped_road_cells"])
            self.assertIn("Site work", (Path(tmp)/"lab_sites.html").read_text())
            lab.build(w.box, w.terrain, columns, work)
            self.assertGreaterEqual(len(w.writes), 2)
            self.assertEqual(sum(map(len, w.writes)), len(work.changes))


if __name__ == "__main__":
    unittest.main()
