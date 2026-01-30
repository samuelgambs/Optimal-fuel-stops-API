"""
Route and fuel-stop logic: one OSRM call, then DB lookups for cheapest stations.
"""
import math
from decimal import Decimal

import requests
from django.conf import settings
from route.models import FuelStation

# Approx miles per degree at equator; adjust for latitude
MI_PER_DEG_LAT = 69.0
OSRM_BASE = getattr(settings, 'OSRM_BASE_URL', 'https://router.project-osrm.org')
RANGE_MI = getattr(settings, 'VEHICLE_RANGE_MILES', 500)
MPG = getattr(settings, 'MPG', 10)
RADIUS_MI = getattr(settings, 'STATION_SEARCH_RADIUS_MILES', 80)


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distance in miles between two (lat, lon) points."""
    R = 3959  # Earth radius miles
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


def get_route_geometry(start_lon: float, start_lat: float, end_lon: float, end_lat: float):
    """
    Single OSRM call: return route GeoJSON geometry, total distance (meters), and
    list of [lon, lat] coordinates along the route.
    """
    coords = f'{start_lon},{start_lat};{end_lon},{end_lat}'
    url = f'{OSRM_BASE}/route/v1/driving/{coords}'
    params = {'overview': 'simplified', 'geometries': 'geojson'}
    r = requests.get(url, params=params, timeout=15)
    r.raise_for_status()
    data = r.json()
    if data.get('code') != 'Ok':
        raise ValueError(data.get('message', 'No route'))
    routes = data.get('routes') or []
    if not routes:
        raise ValueError('No route')
    route = routes[0]
    geometry = route.get('geometry') or {}
    coords_list = list(geometry.get('coordinates') or [])
    distance_m = float(route.get('distance') or 0)
    return geometry, distance_m, coords_list


def coordinates_to_cumulative_miles(coords: list) -> list[tuple[float, float, float]]:
    """Convert list of [lon, lat] to list of (lon, lat, cumulative_miles)."""
    out = []
    cum = 0.0
    for i, c in enumerate(coords):
        lon, lat = float(c[0]), float(c[1])
        if i > 0:
            prev = coords[i - 1]
            cum += haversine_miles(prev[1], prev[0], lat, lon)
        out.append((lon, lat, cum))
    return out


def point_at_miles(coords_with_miles: list[tuple], target_miles: float) -> tuple[float, float] | None:
    """Return (lon, lat) of point along route at target_miles (interpolate between segments)."""
    if not coords_with_miles or target_miles < 0:
        return None
    for i, (lon, lat, cum) in enumerate(coords_with_miles):
        if cum >= target_miles:
            if i == 0:
                return (lon, lat)
            plon, plat, pcum = coords_with_miles[i - 1]
            seg = cum - pcum
            if seg <= 0:
                return (lon, lat)
            t = (target_miles - pcum) / seg
            return (plon + t * (lon - plon), plat + t * (lat - plat))
    return coords_with_miles[-1][:2]


def cheapest_station_near(lat: float, lon: float, radius_mi: float = RADIUS_MI, fallback_nearest: bool = True) -> FuelStation | None:
    """Return FuelStation with lowest price within radius_mi of (lat, lon). If none, return nearest by distance when fallback_nearest."""
    deg = radius_mi / MI_PER_DEG_LAT
    lat_delta = deg
    lon_delta = deg / max(0.01, math.cos(math.radians(lat)))
    qs = FuelStation.objects.filter(
        lat__gte=lat - lat_delta,
        lat__lte=lat + lat_delta,
        lon__gte=lon - lon_delta,
        lon__lte=lon + lon_delta,
    )
    best = None
    best_price = None
    for s in qs:
        d = haversine_miles(lat, lon, s.lat, s.lon)
        if d <= radius_mi and (best_price is None or s.price < best_price):
            best_price = s.price
            best = s
    if best is not None:
        return best
    if not fallback_nearest:
        return None
    # Fallback: nearest station by distance (any distance), then lowest price among those
    all_stations = list(FuelStation.objects.all())
    if not all_stations:
        return None
    by_dist = [(haversine_miles(lat, lon, s.lat, s.lon), s) for s in all_stations]
    by_dist.sort(key=lambda x: (x[0], x[1].price))
    return by_dist[0][1] if by_dist else None


def plan_fuel_stops(
    start_lon: float, start_lat: float, end_lon: float, end_lat: float
) -> tuple[dict, list[dict], Decimal]:
    """
    Get route from OSRM (one call), then compute refuel points and cheapest stations.
    Returns (route_geojson_geometry, list of fuel_stop dicts, total_fuel_cost).
    """
    geometry, distance_m, coords_list = get_route_geometry(start_lon, start_lat, end_lon, end_lat)
    total_miles = distance_m / 1609.344
    coords_with_miles = coordinates_to_cumulative_miles(coords_list)

    refuel_target_miles = []
    m = RANGE_MI - 50  # refuel before running out, e.g. at 450, 950, ...
    while m < total_miles:
        refuel_target_miles.append(m)
        m += RANGE_MI

    fuel_stops = []
    total_cost = Decimal('0')
    prev_miles = 0

    # Short route: one "stop" at midpoint for cost calculation
    if total_miles > 0 and not refuel_target_miles:
        mid = total_miles / 2
        pt = point_at_miles(coords_with_miles, mid)
        if pt:
            lon_pt, lat_pt = pt
            station = cheapest_station_near(lat_pt, lon_pt)
            if station:
                gallons = Decimal(str(total_miles)) / Decimal(str(MPG))
                total_cost = gallons * station.price
                fuel_stops = [{
                    'route_miles': round(mid, 2),
                    'location': {'lat': station.lat, 'lon': station.lon},
                    'station': {
                        'name': station.name,
                        'address': station.address,
                        'city': station.city,
                        'state': station.state,
                        'price_per_gallon': str(station.price),
                    },
                    'gallons': round(float(gallons), 2),
                    'cost': str(round(float(total_cost), 2)),
                }]
                return geometry, fuel_stops, total_cost, total_miles

    for target_mi in refuel_target_miles:
        pt = point_at_miles(coords_with_miles, target_mi)
        if pt is None:
            continue
        lon_pt, lat_pt = pt
        station = cheapest_station_near(lat_pt, lon_pt)
        if not station:
            continue
        segment_miles = min(target_mi, total_miles) - prev_miles
        if segment_miles <= 0:
            continue
        gallons = Decimal(str(segment_miles)) / Decimal(str(MPG))
        stop_cost = gallons * station.price
        total_cost += stop_cost
        fuel_stops.append({
            'route_miles': round(target_mi, 2),
            'location': {'lat': station.lat, 'lon': station.lon},
            'station': {
                'name': station.name,
                'address': station.address,
                'city': station.city,
                'state': station.state,
                'price_per_gallon': str(station.price),
            },
            'gallons': round(float(gallons), 2),
            'cost': str(round(stop_cost, 2)),
        })
        prev_miles = target_mi

    # Add cost for final segment (last refuel point to destination)
    if fuel_stops and prev_miles < total_miles:
        segment_miles = total_miles - prev_miles
        end_lat, end_lon = coords_with_miles[-1][1], coords_with_miles[-1][0]
        end_station = cheapest_station_near(end_lat, end_lon)
        if end_station:
            gallons_last = Decimal(str(segment_miles)) / Decimal(str(MPG))
            total_cost += gallons_last * end_station.price

    return geometry, fuel_stops, total_cost, total_miles
