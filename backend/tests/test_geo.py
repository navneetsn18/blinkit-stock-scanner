"""Unit tests for geo.py grid generation and Haversine."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import math
import pytest
from geo import haversine, generate_grid

def test_haversine_zero():
    assert haversine(28.5, 77.2, 28.5, 77.2) == 0.0

def test_haversine_known():
    # Delhi to Noida approx 20km
    dist = haversine(28.6139, 77.2090, 28.5355, 77.3910)
    assert 18 < dist < 23

def test_grid_home_first():
    grid = generate_grid(28.56, 77.21, 1.5, 5.0)
    assert grid[0]["dist_km"] < 0.01  # first block is home

def test_grid_all_within_radius():
    grid = generate_grid(28.56, 77.21, 1.5, 5.0)
    for b in grid:
        assert b["dist_km"] <= 5.05  # small tolerance for float math

def test_grid_ordered():
    grid = generate_grid(28.56, 77.21, 1.5, 5.0)
    dists = [b["dist_km"] for b in grid]
    for i in range(len(dists) - 1):
        assert dists[i] <= dists[i+1] + 0.01

def test_grid_indices_unique():
    grid = generate_grid(28.56, 77.21, 1.5, 5.0)
    indices = [b["idx"] for b in grid]
    assert len(indices) == len(set(indices))

def test_grid_smaller_block_more_points():
    g15 = generate_grid(28.56, 77.21, 1.5, 5.0)
    g10 = generate_grid(28.56, 77.21, 1.0, 5.0)
    assert len(g10) > len(g15)
