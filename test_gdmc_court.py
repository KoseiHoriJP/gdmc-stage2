"""Exercise the gate and courtyard on a small, isolated plateau."""
from copy import deepcopy
import unittest

from gdmc_court import try_court
from gdmc_postwar import CITADEL, PASS, Network, Survey
from gdmc_regions import area
from gdmc_routing import survey_edges
from gdmc_site_work import work_area


def plateau():
    land = area(40, 0, 56, 49) | area(0, 23, 40, 3)
    cells = area(41, 1, 54, 47) | area(1, 24, 40, 1)

    def height(p):
        return 86

    survey = Survey(land, set(), cells, height, lambda p: "plains", dict.fromkeys(land, 0),
                    lambda pad: {"max_floors": 2}, lambda p: 1, *survey_edges(land, height),
                    prepare=True)
    net = Network(survey, (1, 24), (70, 24))
    net.anchor("gatehouse", CITADEL, net.gate, net.start)
    net.grain_road = [(x, 24) for x in range(1, 71)]
    net.add_road(net.grain_road, 3, "grain_road", PASS)
    net.cut = [(30, z) for z in (23, 24, 25)]
    return net


class CourtTests(unittest.TestCase):
    def test_market_and_granary_face_an_open_yard(self):
        net = plateau()
        net.s.trees = {(x, 19) for x in range(65, 80)}
        self.assertTrue(try_court(net))
        self.assertTrue(net.validate(net.cut))
        lane = net.roads[-1]
        self.assertEqual((lane["purpose"], lane["width"]), ("court_lane", 3))
        self.assertEqual(lane["centerline"][0], net.gate)
        court, = net.public_spaces
        self.assertEqual((court["type"], court["zone"]), ("outer_court", CITADEL))
        self.assertIn(court["access"], lane["centerline"])
        self.assertCountEqual(court["plot_ids"], [p["id"] for p in net.plots[1:]])
        yard = work_area(court)
        self.assertEqual(len(yard), 25)
        self.assertTrue(yard <= net.reserved)
        self.assertTrue(yard.isdisjoint(net.paved | net.s.trees))
        self.assertEqual({p["type"] for p in net.plots}, {"gatehouse", "granary", "market"})
        for plot in net.plots:
            self.assertTrue(yard.isdisjoint(work_area(plot)))
            if plot["type"] != "gatehouse":
                x, z = plot["road_access"]
                self.assertIn((x, z), lane["centerline"])
                i, j = plot["entrance"]
                self.assertIn((2*x-i, 2*z-j), yard)

    def test_failed_market_fit_leaves_no_lane_or_reservation(self):
        net = plateau()
        # The compact granary fits, but even the smallest market cannot fit.
        net.s.limits = lambda pad: {"max_floors": 2} if len(pad) <= 20 else None
        before = deepcopy({key: value for key, value in vars(net).items() if key != "s"})
        self.assertFalse(try_court(net))
        self.assertEqual(before, {key: value for key, value in vars(net).items() if key != "s"})


if __name__ == "__main__":
    unittest.main()
