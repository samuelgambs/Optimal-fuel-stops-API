"""
Load fuel stations from CSV and geocode (city, state) via US Census.
Uses batch geocoding by default (one API call for all unique city/state) — much faster.
Run: python manage.py load_fuel_stations [path/to/fuel-prices-for-be-assessment.csv]
"""
import csv
import io
import tempfile
import time
from pathlib import Path

import requests
from django.conf import settings
from django.core.management.base import BaseCommand

from route.models import FuelStation

BATCH_URL = 'https://geocoding.geo.census.gov/geocoder/locations/addressbatch'
BATCH_MAX = 10_000


def geocode_batch(rows: list[tuple[str, str, str]], debug_callback=None) -> dict[tuple[str, str], tuple[float, float]]:
    """
    rows = [(unique_id, street, city, state), ...]
    Returns {(city, state): (lat, lon)} for matched rows. Census expects: Unique ID, Street, City, State, ZIP.
    """
    if not rows:
        return {}
    out = {}
    for i in range(0, len(rows), BATCH_MAX):
        chunk = rows[i : i + BATCH_MAX]
        with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', newline='', delete=False, encoding='utf-8') as f:
            w = csv.writer(f)
            for uid, street, city, state in chunk:
                w.writerow([uid, street or '1 Main St', city, state, ''])
            path = f.name
        try:
            with open(path, 'rb') as f:
                r = requests.post(
                    BATCH_URL,
                    files={'addressFile': ('batch.csv', f, 'text/csv')},
                    data={'benchmark': getattr(settings, 'CENSUS_BENCHMARK', 'Public_AR_Current')},
                    timeout=120,
                )
            r.raise_for_status()
            text = r.text
        finally:
            Path(path).unlink(missing_ok=True)

        if debug_callback and text:
            debug_callback(text[:2500])

        # Census batch response has NO header: each row is id, address, Match/Tie/No_Match, ..., "lon,lat" in one column
        # Columns: 0=Unique ID, 1=input, 2=Match|Tie|No_Match, 3=Match_Type?, 4=Matched_Address, 5="lon,lat"
        reader = csv.reader(io.StringIO(text))
        for row in reader:
            if len(row) < 6:
                continue
            status = (row[2] or '').strip()
            if status not in ('Match', 'Tie'):
                continue
            coords_str = (row[5] or '').strip()
            if not coords_str:
                continue
            parts = coords_str.split(',')
            if len(parts) != 2:
                continue
            try:
                lon = float(parts[0].strip())
                lat = float(parts[1].strip())
            except ValueError:
                continue
            uid = (row[0] or '').strip().strip('"')
            if '|' in uid:
                city, state = uid.split('|', 1)
                out[(city.strip(), state.strip())] = (lat, lon)
    return out


def geocode_city_state_single(street: str, city: str, state: str) -> tuple[float | None, float | None]:
    """Single-record fallback (slow). Return (lat, lon)."""
    city = (city or '').strip()
    state = (state or '').strip()[:2].upper()
    street = (street or '1 Main St').strip()[:100]
    if not city or not state:
        return None, None
    url = getattr(settings, 'CENSUS_GEOCODER_URL', 'https://geocoding.geo.census.gov/geocoder/locations/address')
    params = {
        'street': street or '1 Main St',
        'city': city,
        'state': state,
        'benchmark': getattr(settings, 'CENSUS_BENCHMARK', 'Public_AR_Current'),
        'format': 'json',
    }
    try:
        r = requests.get(url, params=params, timeout=10)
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


class Command(BaseCommand):
    help = 'Load fuel stations from CSV and geocode by city/state (US Census). Uses batch API by default (fast).'

    def add_arguments(self, parser):
        parser.add_argument(
            'csv_path',
            nargs='?',
            default=str(Path(settings.BASE_DIR) / 'fuel-prices-for-be-assessment.csv'),
            help='Path to fuel prices CSV',
        )
        parser.add_argument(
            '--geocode-delay',
            type=float,
            default=0.15,
            help='Seconds between Census API calls when using single-record mode (default 0.15)',
        )
        parser.add_argument(
            '--limit',
            type=int,
            default=0,
            help='Max rows to process (0 = no limit). Use for quick demo.',
        )
        parser.add_argument(
            '--no-batch',
            action='store_true',
            help='Use one API call per unique city/state (slow, use only if batch fails).',
        )
        parser.add_argument(
            '--debug',
            action='store_true',
            help='Print first 2500 chars of Census batch response (to inspect column names).',
        )

    def handle(self, *args, **options):
        csv_path = Path(options['csv_path'])
        delay = options['geocode_delay']
        limit = options['limit']
        use_batch = not options['no_batch']
        debug = options.get('debug', False)
        if not csv_path.exists():
            self.stderr.write(self.style.ERROR(f'File not found: {csv_path}'))
            return

        # First pass: collect unique (city, state) and all data rows; keep first city name per (city_lower, state)
        unique_places = {}  # (city_lower, state) -> city_original
        rows_data = []
        with open(csv_path, newline='', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                if limit and len(rows_data) >= limit:
                    break
                city = (row.get('City') or '').strip()
                state = (row.get('State') or '').strip()[:2].upper()
                if not city or not state:
                    continue
                try:
                    price = float(row.get('Retail Price', 0))
                except (TypeError, ValueError):
                    continue
                name = (row.get('Truckstop Name') or '').strip()[:255]
                address = (row.get('Address') or '').strip()[:255]
                street = address or '1 Main St'
                key = (city.lower(), state)
                if key not in unique_places:
                    unique_places[key] = city
                rows_data.append((city, state, name, address, street, price))

        coord_cache = {}

        if use_batch and unique_places:
            self.stdout.write(f'Geocoding {len(unique_places)} unique city/state in one batch request...')
            batch_rows = []
            for (city_lower, state), city_orig in unique_places.items():
                uid = f'{city_orig}|{state}'
                batch_rows.append((uid, '1 Main St', city_orig, state))
            try:
                raw = geocode_batch(
                    batch_rows,
                    debug_callback=lambda t: self.stdout.write(self.style.WARNING(f'Census response (first 2500 chars):\n{t}')) if debug else None,
                )
                # raw keys are (city, state) from our uid split; normalize to (city_lower, state)
                coord_cache = {(c.strip().lower(), s): (lat, lon) for (c, s), (lat, lon) in raw.items()}
                self.stdout.write(self.style.SUCCESS(f'Batch matched {len(coord_cache)} locations.'))
            except Exception as e:
                self.stderr.write(self.style.WARNING(f'Batch geocoding failed: {e}. Use --no-batch for single calls.'))
                coord_cache = {}

        created = 0
        skipped_no_coords = 0

        for city, state, name, address, street, price in rows_data:
            cache_key = (city.lower(), state)
            if cache_key not in coord_cache and not use_batch:
                lat, lon = geocode_city_state_single(street, city, state)
                coord_cache[cache_key] = (lat, lon)
                time.sleep(delay)
            lat, lon = coord_cache.get(cache_key, (None, None))

            if lat is None or lon is None:
                skipped_no_coords += 1
                continue

            FuelStation.objects.create(
                city=city,
                state=state,
                name=name,
                address=address,
                lat=lat,
                lon=lon,
                price=price,
            )
            created += 1

        self.stdout.write(
            self.style.SUCCESS(
                f'Created {created} stations, skipped (no coords) {skipped_no_coords}'
            )
        )
