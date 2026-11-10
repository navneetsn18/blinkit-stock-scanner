"""Unit tests for geo.py grid generation and Haversine."""
import sys, os
import unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from geo import haversine, generate_grid, generate_bounds_grid


class TestGeo(unittest.TestCase):
    def test_haversine_zero(self):
        self.assertEqual(haversine(28.5, 77.2, 28.5, 77.2), 0.0)

    def test_haversine_known(self):
        # Delhi to Noida approx 20km
        dist = haversine(28.6139, 77.2090, 28.5355, 77.3910)
        self.assertTrue(18 < dist < 23)

    def test_grid_home_first(self):
        grid = generate_grid(28.56, 77.21, 1.5, 5.0)
        self.assertLess(grid[0]["dist_km"], 0.01)

    def test_grid_all_within_radius(self):
        grid = generate_grid(28.56, 77.21, 1.5, 5.0)
        for b in grid:
            self.assertLessEqual(b["dist_km"], 5.05)

    def test_grid_ordered(self):
        grid = generate_grid(28.56, 77.21, 1.5, 5.0)
        # Rings should be non-decreasing from home outward
        rings = [round(b["dist_km"] / 1.5) for b in grid]
        for i in range(len(rings) - 1):
            self.assertLessEqual(rings[i], rings[i+1])

    def test_grid_indices_unique(self):
        grid = generate_grid(28.56, 77.21, 1.5, 5.0)
        indices = [b["idx"] for b in grid]
        self.assertEqual(len(indices), len(set(indices)))

    def test_grid_smaller_block_more_points(self):
        g15 = generate_grid(28.56, 77.21, 1.5, 5.0)
        g10 = generate_grid(28.56, 77.21, 1.0, 5.0)
        self.assertGreater(len(g10), len(g15))

    def test_bounds_grid_generation(self):
        # 3km x 3km area around Delhi
        # ~0.027 deg lat, ~0.03 deg lon
        bounds_grid = generate_bounds_grid(
            north=28.65, south=28.62,
            east=77.06, west=77.03,
            block_km=1.0,
            origin_lat=28.635, origin_lon=77.045
        )
        self.assertGreater(len(bounds_grid), 0)
        self.assertLessEqual(len(bounds_grid), 25)
        # All points should be within bounds
        for b in bounds_grid:
            self.assertTrue(28.619 <= b["center_lat"] <= 28.651)
            self.assertTrue(77.029 <= b["center_lon"] <= 77.061)
        # Indices unique
        indices = [b["idx"] for b in bounds_grid]
        self.assertEqual(len(indices), len(set(indices)))


if __name__ == '__main__':
    unittest.main()
