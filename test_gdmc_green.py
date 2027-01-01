"""Small isolated riverbanks for the village street, green and rear path."""
from copy import deepcopy
import unittest

from gdmc_postwar import VILLAGE, Network, Survey
from gdmc_regions import area, walk_distances
from gdmc_routing import neighbors, survey_edges
from gdmc_site_work import summarize, work_area
from gdmc_village import try_green, back_lane


def bank(width, depth, *, rotate=False, rise=0, start=(1, 9)):
    """Rotate a small river terrace without changing its available housing frontage."""
    def orient(p):
        return p[::-1] if rotate else p

    land = {orient(p) for p in area(0, 0, width, depth)}
    cells = {orient(p) for p in area(1, 1, width-2, depth-2)}
    water = {orient(p) for p in area(-1, 0, 1, depth)}

    def height(p):
        if p in water:
            return 62
        return 65 + (rise if orient(p)[0] >= 5 else 0)

    survey = Survey(land, water, cells, height, lambda p: "plains", dict.fromkeys(land, rise),
                    lambda pad: {"max_floors": 2}, lambda p: 1, *survey_edges(land, height),
                    prepare=True)
    net = Network(survey, orient(start), orient((90, 9)))
    net.grain_road = [net.start]
    return net


class GreenTests(unittest.TestCase):
    def test_facing_rows_on_both_street_axes(self):
        for rotate in (False, True):
            with self.subTest(rotate=rotate):
                net = bank(19, 24, rotate=rotate)
                self.assertIsNotNone(try_green(net))
                green, = net.public_spaces
                self.assertEqual((green["type"], green["rows"]), ("village_green", 2))
                self.assertCountEqual(green["plot_ids"], [p["id"] for p in net.plots])
                space = work_area(green)
                self.assertEqual(len(space), 15*4)
                self.assertTrue(space <= net.reserved)
                self.assertTrue(net.reserved.isdisjoint(net.paved))
                self.assertEqual(len(net.reserved), len(space) + 6*5*8)
                reachable = walk_distances(net.start, net.paved, net.s.height)
                self.assertIn(green["access"], reachable)
                lane = {p for r in net.roads if r["width"] == 3 for p in r["centerline"]}
                walk = {p for r in net.roads if r["purpose"] == "green_walk" for p in r["centerline"]}
                # Front doors line up across the green. Crofts face away from it.
                along, across = (1, 0) if rotate else (0, 1)
                doors = {(p["entrance"][along], p["entrance"][across]) for p in net.plots}
                self.assertEqual(doors, {(u, v) for u in (4, 9, 14) for v in (7, 16)})
                for plot in net.plots:
                    door, access = plot["entrance"], plot["road_access"]
                    self.assertIn(access, reachable)
                    self.assertIn(door, work_area(plot))
                    self.assertEqual(door[along], access[along])
                    rear = {p[across] for p in work_area({"polygon": plot["croft"]})}
                    if door[across] == 7:
                        self.assertIn(access, lane)
                        self.assertLess(max(rear), door[across])
                    else:
                        self.assertIn(access, walk)
                        self.assertGreater(min(rear), door[across])

    def test_narrow_bank_keeps_one_short_row_without_a_return_walk(self):
        net = bank(14, 15)
        self.assertIsNotNone(try_green(net))
        green, = net.public_spaces
        self.assertEqual((green["rows"], len(net.plots)), (1, 2))
        self.assertEqual(len(work_area(green)), 10*4)
        self.assertEqual({r["purpose"] for r in net.roads}, {"green_lane"})
        self.assertTrue(net.reserved.isdisjoint(net.paved))

    def test_green_access_avoids_preserved_tree(self):
        net = bank(14, 15)
        net.s.trees = {(6, 11)}
        self.assertIsNotNone(try_green(net))
        green, = net.public_spaces
        x, z = green["access"]
        self.assertNotIn((x, z+2), net.s.trees)
        self.assertIn((x, z+2), work_area(green))

    def test_one_block_rise_levels_only_house_pads(self):
        net = bank(19, 24, rise=1)
        net.s.trees = {(3, 1), (3, 5), (3, 12)}  # Croft, house, green.
        self.assertIsNotNone(try_green(net))
        work = summarize(net.plots, net.paved, net.s)
        self.assertEqual(work["trees"], [[3, 5]])
        grades = {(x, z): new for x, z, old, new in work["grading"]}
        self.assertTrue(grades)
        pads = set().union(*(work_area(p) for p in net.plots))
        self.assertTrue(grades.keys() <= pads)
        self.assertTrue(pads.isdisjoint(net.paved | work_area(net.public_spaces[0])))
        reachable = walk_distances(net.start, net.paved, net.s.height)
        for plot in net.plots:
            self.assertEqual({grades.get(p, net.s.height(p)) for p in work_area(plot)},
                             {plot["entrance_height"]})
            self.assertTrue(any(p in reachable and abs(net.s.height(p)-plot["entrance_height"]) <= 1
                                for p in neighbors(plot["entrance"])))
        for road in net.roads:
            levels = road["elevation"]["surface_y"]
            self.assertEqual(levels, [net.s.height(p) for p in road["centerline"]])
            self.assertTrue(all(abs(a-b) <= 1 for a, b in zip(levels, levels[1:])))

    def test_failed_fit_preserves_the_existing_network(self):
        for reason in ("cliff", "second house blocked"):
            with self.subTest(reason=reason):
                net = bank(14, 15, rise=3 if reason == "cliff" else 0)
                if reason == "second house blocked":
                    net.s.limits = lambda pad: {"max_floors": 1} if max(pad)[0] < 7 else None
                before = deepcopy({k: v for k, v in vars(net).items() if k != "s"})
                self.assertIsNone(try_green(net))
                self.assertEqual(before, {k: v for k, v in vars(net).items() if k != "s"})

    def test_back_lane_must_shorten_the_walk_to_a_working_site(self):
        net = bank(24, 16, start=(1, 10))
        group = try_green(net)
        self.assertIsNotNone(group)
        count = len(net.roads)
        back_lane(net, group)
        self.assertEqual(len(net.roads), count)
        # A detour east around the end of the row reaches a landing behind the gardens.
        path = ([(x, 10) for x in range(17, 23)] + [(22, z) for z in range(9, -1, -1)]
                + [(x, 0) for x in range(21, 16, -1)])
        net.add_road(path, 1, "footpath", VILLAGE)
        net.plots.append({"type": "landing", "road_access": path[-1]})
        before = walk_distances(net.start, net.paved, net.s.height)[path[-1]]
        back_lane(net, group)
        after = walk_distances(net.start, net.paved, net.s.height)[path[-1]]
        lane = net.roads[-1]
        self.assertEqual((lane["purpose"], lane["width"]), ("back_lane", 1))
        self.assertGreaterEqual(before-after, 4)
        self.assertEqual(lane["walk_steps_saved"], before-after)
        self.assertTrue(net.paved.isdisjoint(net.reserved))


if __name__ == "__main__":
    unittest.main()
