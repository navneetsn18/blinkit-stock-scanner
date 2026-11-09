import math
from typing import List, Tuple

def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return distance in km between two lat/lon points."""
    R = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlambda/2)**2
    return 2 * R * math.asin(math.sqrt(a))

def generate_grid(home_lat: float, home_lon: float, block_km: float, radius_km: float) -> List[dict]:
    """
    Generate square grid blocks centered on home, clipped to radius circle.
    Returns list of dicts with keys: idx, center_lat, center_lon, dist_km
    sorted by dist_km then angle (spiral outward from home).
    """
    dlat = block_km / 111.0
    dlon = block_km / (111.0 * math.cos(math.radians(home_lat)))
    n = math.ceil(radius_km / block_km)
    
    blocks = []
    for i in range(-n, n + 1):
        for j in range(-n, n + 1):
            clat = home_lat + i * dlat
            clon = home_lon + j * dlon
            dist = haversine(home_lat, home_lon, clat, clon)
            if dist <= radius_km:
                angle = math.atan2(j, i)  # angle for consistent spiral order
                blocks.append({
                    "center_lat": clat,
                    "center_lon": clon,
                    "dist_km": dist,
                    "angle": angle,
                })
    
    # Sort: nearest first, then by angle for smooth visual sweep
    blocks.sort(key=lambda b: (round(b["dist_km"] / block_km), b["angle"]))
    
    result = []
    for idx, b in enumerate(blocks):
        result.append({
            "idx": idx,
            "center_lat": b["center_lat"],
            "center_lon": b["center_lon"],
            "dist_km": b["dist_km"],
        })
    return result
