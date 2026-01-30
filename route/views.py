"""
API: start/finish locations (USA) -> route map, optimal fuel stops, total fuel cost.
Accepts coordinates or addresses (geocoded via US Census).
"""
import requests
from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.http import require_GET
from django.views.decorators.csrf import csrf_exempt

from route.services import plan_fuel_stops

CENSUS_URL = getattr(settings, 'CENSUS_GEOCODER_URL', '')
CENSUS_BENCHMARK = getattr(settings, 'CENSUS_BENCHMARK', 'Public_AR_Current')


def _geocode_census(address: str) -> tuple[float | None, float | None]:
    """Try Census onelineaddress. Returns (lat, lon) or (None, None)."""
    params = {
        'address': address.strip()[:200],
        'benchmark': CENSUS_BENCHMARK,
        'format': 'json',
    }
    try:
        r = requests.get(
            'https://geocoding.geo.census.gov/geocoder/locations/onelineaddress',
            params=params,
            timeout=8,
        )
        r.raise_for_status()
        data = r.json()
        matches = data.get('result', {}).get('addressMatches') or []
        if not matches:
            return None, None
        coords = matches[0].get('coordinates', {})
        x, y = coords.get('x'), coords.get('y')
        if x is not None and y is not None:
            return float(y), float(x)
    except Exception:
        pass
    return None, None


def _geocode_nominatim(address: str) -> tuple[float | None, float | None]:
    """Fallback: Nominatim (OSM) accepts city/state. Returns (lat, lon) or (None, None)."""
    try:
        r = requests.get(
            'https://nominatim.openstreetmap.org/search',
            params={'q': address.strip()[:200], 'format': 'json', 'limit': 1, 'countrycodes': 'us'},
            headers={'User-Agent': 'FuelRouteAPI/1.0'},
            timeout=8,
        )
        r.raise_for_status()
        data = r.json()
        if not data:
            return None, None
        item = data[0]
        lat = item.get('lat')
        lon = item.get('lon')
        if lat is not None and lon is not None:
            return float(lat), float(lon)
    except Exception:
        pass
    return None, None


def geocode_address(address: str):
    """Geocode one-line address (USA). Census first, then Nominatim for city/state. Returns (lat, lon) or (None, None)."""
    if not address:
        return None, None
    address = address.strip()[:200]
    # Try Census (good for full US addresses)
    lat, lon = _geocode_census(address)
    if lat is not None and lon is not None:
        return lat, lon
    # Try with "1 Main St, City, ST" for Census
    if ',' in address:
        parts = [p.strip() for p in address.split(',', 2)]
        if len(parts) <= 2 and len(parts[-1]) <= 3:
            lat, lon = _geocode_census('1 Main St, ' + address)
            if lat is not None and lon is not None:
                return lat, lon
    # Fallback: Nominatim (works for "Dallas, TX", "Chicago, IL", etc.)
    return _geocode_nominatim(address)


@require_GET
@csrf_exempt
def route_plan(request):
    """
    GET /api/route/
    Params (option A): start_lat, start_lon, end_lat, end_lon
    Params (option B): start_address, end_address (one-line USA addresses)
    Returns: route (GeoJSON), fuel_stops, total_fuel_cost_usd, total_distance_miles
    """
    start_lat = request.GET.get('start_lat')
    start_lon = request.GET.get('start_lon')
    end_lat = request.GET.get('end_lat')
    end_lon = request.GET.get('end_lon')
    start_address = request.GET.get('start_address', '').strip()
    end_address = request.GET.get('end_address', '').strip()

    if start_lat and start_lon and end_lat and end_lon:
        try:
            start_lat = float(start_lat)
            start_lon = float(start_lon)
            end_lat = float(end_lat)
            end_lon = float(end_lon)
        except (TypeError, ValueError):
            return JsonResponse(
                {'error': 'Invalid start_lat/start_lon/end_lat/end_lon'},
                status=400,
            )
    elif start_address and end_address:
        start_lat, start_lon = geocode_address(start_address)
        end_lat, end_lon = geocode_address(end_address)
        if start_lat is None or start_lon is None:
            return JsonResponse(
                {'error': 'Could not geocode start_address'},
                status=400,
            )
        if end_lat is None or end_lon is None:
            return JsonResponse(
                {'error': 'Could not geocode end_address'},
                status=400,
            )
    else:
        return JsonResponse(
            {
                'error': 'Provide either (start_lat, start_lon, end_lat, end_lon) '
                         'or (start_address, end_address)'
            },
            status=400,
        )

    try:
        geometry, fuel_stops, total_cost, total_miles = plan_fuel_stops(
            start_lon, start_lat, end_lon, end_lat
        )
    except ValueError as e:
        return JsonResponse({'error': str(e)}, status=400)
    except requests.RequestException as e:
        return JsonResponse(
            {'error': f'Routing service error: {str(e)}'},
            status=502,
        )

    return JsonResponse({
        'route': geometry,
        'fuel_stops': fuel_stops,
        'total_fuel_cost_usd': str(round(total_cost, 2)),
        'total_distance_miles': round(total_miles, 2),
        'vehicle_mpg': getattr(settings, 'MPG', 10),
        'vehicle_range_miles': getattr(settings, 'VEHICLE_RANGE_MILES', 500),
    }, json_dumps_params={'indent': 2})
