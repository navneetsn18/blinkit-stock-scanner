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


def generate_bounds_grid(
    north: float,
    south: float,
    east: float,
    west: float,
    block_km: float,
    origin_lat: float = None,
    origin_lon: float = None
) -> List[dict]:
    """
    Generate square grid blocks dividing a custom marked area (bounding box) into small chunks.
    Sorted in outward spiral from origin (home or area center) so nearest chunks are scanned first.
    """
    min_lat, max_lat = min(south, north), max(south, north)
    min_lon, max_lon = min(west, east), max(west, east)

    mid_lat = (min_lat + max_lat) / 2.0
    mid_lon = (min_lon + max_lon) / 2.0

    ref_lat = origin_lat if origin_lat is not None else mid_lat
    ref_lon = origin_lon if origin_lon is not None else mid_lon

    dlat = block_km / 111.0
    dlon = block_km / (111.0 * math.cos(math.radians(mid_lat)))

    lat_span = max_lat - min_lat
    lon_span = max_lon - min_lon

    # Number of chunks along latitude and longitude
    steps_lat = max(1, math.ceil(lat_span / dlat))
    steps_lon = max(1, math.ceil(lon_span / dlon))

    step_dlat = lat_span / steps_lat
    step_dlon = lon_span / steps_lon

    blocks = []
    for i in range(steps_lat):
        clat = min_lat + (i + 0.5) * step_dlat
        for j in range(steps_lon):
            clon = min_lon + (j + 0.5) * step_dlon
            dist = haversine(ref_lat, ref_lon, clat, clon)
            angle = math.atan2(clon - ref_lon, clat - ref_lat)
            blocks.append({
                "center_lat": clat,
                "center_lon": clon,
                "dist_km": dist,
                "angle": angle,
            })

    # Sort outward from reference point
    blocks.sort(key=lambda b: (round(b["dist_km"] / max(0.1, block_km)), b["angle"]))

    result = []
    for idx, b in enumerate(blocks):
        result.append({
            "idx": idx,
            "center_lat": b["center_lat"],
            "center_lon": b["center_lon"],
            "dist_km": b["dist_km"],
        })
    return result
