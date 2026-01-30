# Fuel Route API (Django)

API that accepts start and end locations within the USA and returns the route geometry, cost-effective fuel stops along the route, and total fuel cost (10 mpg, 500-mile range).

## Requirements

- Python 3.10+
- Django (see `requirements.txt`)

## Installation

```bash
python -m venv .venv
.venv\Scripts\activate   # Windows
pip install -r requirements.txt
python manage.py migrate
```

## Loading fuel prices (CSV)

Place `fuel-prices-for-be-assessment.csv` at the project root. The command uses **batch geocoding** (one Census API call for all unique city/state) so the full file loads in about 30–40 seconds:

```bash
python manage.py load_fuel_stations
# or with explicit path:
python manage.py load_fuel_stations fuel-prices-for-be-assessment.csv
```

Options: `--limit=N` (max rows, for a quick demo), `--no-batch` (fallback: one API call per city/state, slow), `--debug` (print Census response sample).

## Running the server

```bash
python manage.py runserver
```

The API is available at `http://127.0.0.1:8000/api/route/`.

## API – Postman / cURL

**Endpoint:** `GET /api/route/`

### Option A – Coordinates (recommended for quick tests; 1 OSRM call)

- `start_lat`, `start_lon`, `end_lat`, `end_lon` (numbers)

Postman example:

- Method: **GET**
- URL: `http://127.0.0.1:8000/api/route/`
- Params:
  - `start_lat` = 34.0522
  - `start_lon` = -118.2437
  - `end_lat` = 40.7128
  - `end_lon` = -74.0060

(Los Angeles → New York)

### Option B – Addresses (geocoding + 1 OSRM)

- `start_address`, `end_address` (one-line USA addresses; Census first, Nominatim fallback for "City, ST")

Example:

- `start_address` = Los Angeles, CA
- `end_address` = New York, NY

### Response (example)

```json
{
  "route": {
    "type": "LineString",
    "coordinates": [[lon, lat], ...]
  },
  "fuel_stops": [
    {
      "route_miles": 450.0,
      "location": { "lat": ..., "lon": ... },
      "station": {
        "name": "...",
        "address": "...",
        "city": "...",
        "state": "...",
        "price_per_gallon": "3.25"
      },
      "gallons": 45.0,
      "cost": "146.25"
    }
  ],
  "total_fuel_cost_usd": "450.00",
  "total_distance_miles": 2789.5,
  "vehicle_mpg": 10,
  "vehicle_range_miles": 500
}
```

- **route**: route geometry as GeoJSON (LineString) for drawing the map.
- **fuel_stops**: suggested stops (cheapest stations near the route within 500-mile range).
- **total_fuel_cost_usd**: total fuel cost assuming 10 mpg.
- **total_distance_miles**: total route distance (OSRM).

### cURL (coordinates)

```bash
curl "http://127.0.0.1:8000/api/route/?start_lat=34.0522&start_lon=-118.2437&end_lat=40.7128&end_lon=-74.0060"
```

## External APIs (free)

- **Route / map:** [OSRM](https://project-osrm.org/) – `https://router.project-osrm.org` (1 call per API request).
- **Geocoding (optional):** US Census first; if that fails (e.g. "City, ST" only), OpenStreetMap Nominatim is used as fallback. Load command uses Census batch only.

## Configuration (optional)

In `config/settings.py`:

- `OSRM_BASE_URL` – OSRM server
- `VEHICLE_RANGE_MILES` (500), `MPG` (10), `STATION_SEARCH_RADIUS_MILES` (80)
- `CENSUS_GEOCODER_URL`, `CENSUS_BENCHMARK` – geocoding
