# LoopWheeGo — Backend

> **Source available for reference.** You can use the hosted app and build
> your own implementation of its ideas. Reusing new LoopWheeGo code requires
> written permission. See the [central license](https://github.com/Vulcanite/loopwheego/blob/main/LICENSE)
> and [component notice](LICENSE). [Earlier MIT grants](MIT-NOTICE.txt) remain in effect.

FastAPI backend for LoopWheeGo, a walking and cycling route planner for Singapore. It generates closed-loop and A-to-B routes via self-hosted OSRM, ranks nearby POIs from OpenStreetMap, and exports GPX. Bounds checks, the places cache, and hawker-centre categories are Singapore-specific by design — this is not a general-purpose worldwide router.

## Tech Stack

- **Python 3.12** + FastAPI + Uvicorn
- **OSRM** — two Docker containers (foot + bicycle profiles)
- **Overpass API** — OSM-based POI discovery
- **gpxpy** — GPX file generation

## Prerequisites

- Python 3.12+
- Docker (for OSRM containers)

## OSRM Setup

Download and process OSM data before running the backend for the first time:

```bash
mkdir osrm-data && cd osrm-data

# Download region (example: Malaysia/Singapore/Brunei)
wget http://download.geofabrik.de/asia/malaysia-singapore-brunei-latest.osm.pbf

# Foot profile
docker run -t -v "${PWD}:/data" ghcr.io/project-osrm/osrm-backend:v6.0.0 osrm-extract -p /opt/foot.lua /data/malaysia-singapore-brunei-latest.osm.pbf
docker run -t -v "${PWD}:/data" ghcr.io/project-osrm/osrm-backend:v6.0.0 osrm-partition /data/malaysia-singapore-brunei-latest.osrm
docker run -t -v "${PWD}:/data" ghcr.io/project-osrm/osrm-backend:v6.0.0 osrm-customize /data/malaysia-singapore-brunei-latest.osrm

# Bicycle profile (copy pbf, process separately)
cp malaysia-singapore-brunei-latest.osm.pbf bike.osm.pbf
docker run -t -v "${PWD}:/data" ghcr.io/project-osrm/osrm-backend:v6.0.0 osrm-extract -p /opt/bicycle.lua /data/bike.osm.pbf
docker run -t -v "${PWD}:/data" ghcr.io/project-osrm/osrm-backend:v6.0.0 osrm-partition /data/bike.osrm
docker run -t -v "${PWD}:/data" ghcr.io/project-osrm/osrm-backend:v6.0.0 osrm-customize /data/bike.osrm
```

## Setup & Start

```bash
chmod +x setup.sh
./setup.sh             # starts OSRM + Nominatim via Docker Compose, venv, and FastAPI
./setup.sh --no-reload # production mode (no hot reload)
./setup.sh --no-docker # skip Docker services if they are already managed separately
./setup.sh --with-elevation # also start OpenTopoData
./setup.sh --with-overpass  # also start Overpass
```

The script is idempotent — safe to re-run. It will skip steps already completed.
By default it starts only the core local services. OpenTopoData and Overpass are compose profiles because their imports/builds are heavier.

### Environment Variables

For local development, `setup.sh` creates a private `.env` with a random proxy secret on first run. Set the same `API_PROXY_SECRET` in the frontend server environment. When configuring manually, generate one with `openssl rand -base64 48` and restrict the file with `chmod 600 .env`. Never share the secret with the browser.

| Variable             | Default                                  | Description                   |
|----------------------|------------------------------------------|-------------------------------|
| `OSRM_FOOT_URL`      | `http://localhost:5000`                  | Foot OSRM container              |
| `OSRM_BIKE_URL`      | `http://localhost:5001`                  | Bicycle OSRM container           |
| `ALLOW_PUBLIC_OSRM_FALLBACK` | `false`                          | Allow fallback to public OSRM     |
| `NOMINATIM_BASE_URL` | `http://localhost:8080`                  | Local Nominatim container        |
| `ELEVATION_API_URL`  | `http://localhost:2999/v1/srtm30m`       | Local OpenTopoData endpoint      |
| `ENABLE_POIS`        | `true`                                   | Enable legacy Overpass discovery |
| `CORS_ORIGINS`       | `http://localhost:3000`                  | Allowed frontend origins         |
| `CONTAINER_DATA_DIR` | `/home/ubuntu/container-data`            | Docker bind-mount root for OSRM/OpenTopoData data |
| `GENERATION_TIMEOUT_S` | `18` | Deadline for the whole route request (seconds) |
| `ELEVATION_TIMEOUT_S` | `5` | Optional elevation budget per route, including queuing (seconds) |
| `PLACES_TIMEOUT_S` | `6` | Places lookup budget per Explorer request. Routes are returned without places after it (seconds) |
| `ROUTE_TIMEOUT_S`    | `45`                                     | OSRM request timeout (seconds)   |
| `OVERPASS_URL`       | `http://localhost:12345/api/interpreter` | Local Overpass endpoint          |
| `API_PROXY_SECRET`   | _(empty)_                                | Shared secret required by protected API routers |
| `APP_ENV`            | `development`                            | Deployment environment. All environments require a proxy secret |

## API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | Checks both OSRM profiles and Nominatim, returns 503 on failure |
| `GET` | `/geocode/search` | Local address search without public failover |
| `POST` | `/routes/generate-variants` | Generate route variants (loop or A-to-B) |
| `POST` | `/routes/discover-pois` | Discover POIs along a route |
| `POST` | `/routes/export/gpx` | Export route + POIs as GPX |
| `GET` | `/places/suggested` | List suggested places for the region |

All endpoints except `/health` require `X-LoopWheeGo-Proxy-Token` in every environment. Missing and placeholder secrets prevent startup. In production, set `APP_ENV=production` and configure the same `API_PROXY_SECRET` in the Next.js frontend.

## Refreshing Cached Explorer Places

The curated Explorer cache lives at `app/data/singapore_places_cached.json`.
Explorer route generation reads that cache at runtime, and `/places/suggested`
serves it directly for fast map previews. Route-specific Explorer POIs and the
legacy `/routes/discover-pois` endpoint can still query the local Overpass
container within a bounded route area.

The maintainer script supports a safer fetch/build/validate pipeline:

```bash
python3 scripts/update_cached_places.py fetch
python3 scripts/update_cached_places.py build
python3 scripts/update_cached_places.py validate
python3 scripts/update_cached_places.py refresh
```

Notes:
- Raw per-category snapshots are stored under `app/data/raw_places/`.
- `refresh` fetches fresh snapshots, builds to a temporary file, validates it, and only then replaces the live cache.
- `validate` is lenient by default about legacy categories already present in an older cache. Use `--strict-categories` to fail on categories outside the current Explorer target set.

## Running Tests

Tests exercise routing, geometry, service failures, configuration and proxy authentication. HTTP responses are mocked so the suite needs no Docker services.

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

The deploy smoke script loads FastAPI in-process and checks the local OSRM Foot, OSRM Cycle, Nominatim, Overpass, and OpenTopoData containers before exercising route scenarios. Run it from the backend root after those services are up:

```bash
python -m scripts.test_routes
```

## Development Checks

Install the development tools when you want linting in addition to runtime dependencies:

```bash
python -m pip install -r requirements-dev.txt
ruff check app scripts tests
```

## Local route benchmark

Use the same benchmark script, local services, map extract, profiles, places cache and machine limits on both revisions. Record these settings and commit IDs with the report. Use the standard localhost ports above for call counts. The benchmark runs the FastAPI handler in-process. Never point it at production.

Run the following on the baseline revision, then repeat on the candidate with `after` in place of `before`. If the older checkout lacks the benchmark script, copy just `scripts/benchmark.py` into its scripts directory.

```bash
python -m scripts.benchmark > /tmp/before.jsonl
python -m scripts.benchmark --load 20 >> /tmp/before.jsonl
```

From the candidate checkout, compare the matching runs.

```bash
python -m scripts.compare_benchmarks /tmp/before.jsonl /tmp/after.jsonl \
  --geojson /tmp/routes.geojson > /tmp/comparison.md
```

The serial suite covers 102 feasible requests and one impossible trip, each measured three times. It includes 3 km and 18-minute rides across 11 starts, timed walks and rides up to three hours, and single and multiple mandatory stops. Add replays fixed suggestions from the original 90-minute trips so both versions receive identical coordinates. The concurrent mix keeps the original 20 requests. Run a separate overload check with `--load 21 --repeats 1` at the default limit of 20.

The report separates run 0 (warmup) from measured requests at each load. Each usable request needs at least one route within 150 m of both endpoints and 120 m of all required stops. It flags any alternative that misses those limits. Options sharing at least 88% of the longer route's unique edge distance count once. Inspect lost trips, fewer options and increases over five percentage points in first-route mean absolute target error or retraced distance share. These are proposed review thresholds. The deliberately impossible trip is reported separately.

A route can still be usable during a places outage. The report flags those responses separately and excludes them from category averages. A successful lookup with no matching places counts as zero. Reached counts requested categories represented within 100 m of the first route. Suggested includes those and any other requested categories in the returned suggestions.

For side-by-side review, open the GeoJSON twice in a local map viewer and filter by `trip`, `load` and `version` (before or after). Option 1 is the first choice. The export contains every alternative from the first measured run. Check access, crossings and detours on the map and in person. Keep the output files outside the repository.

### Cycling road mix

Export the same local OSM extract used by the routing profiles. This optional analysis needs Osmium only for the export.

```bash
osmium export --geometry-types=linestring -f geojsonseq sg.osm.pbf > /tmp/roads.geojsonseq
python -m scripts.cycling_mix /tmp/before.jsonl /tmp/after.jsonl /tmp/roads.geojsonseq > /tmp/cycling.md
```

The report counts distance along the first cycling option in the first measured serial pass, including repeated segments. It matches edges in either direction at six decimal places. Path includes cycleways, paths, footways, pedestrian ways and bridleways. Local includes residential, living street and service roads. Major includes motorway through tertiary roads and links. Other tags, conflicting matches and unmatched geometry stay unclassified. The total compares only trips with results on both sides. These tags cannot establish traffic levels, bicycle access or safety.
