import asyncio
import logging
import os
from contextlib import asynccontextmanager

import httpx
from fastapi import Depends, FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware

from app.routers import geocode, places, routes
from app.security import require_proxy_auth, validate_security_config
from app.services.external_endpoints import (
    LOCAL_NOMINATIM_BASE_URL,
    LOCAL_OSRM_BIKE_BASE_URL,
    LOCAL_OSRM_FOOT_BASE_URL,
    TLS_CONTEXT,
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_security_config()
    yield


def _parse_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS", "http://localhost:3000")
    return [o.strip() for o in raw.split(",") if o.strip()]


app = FastAPI(title="LoopWheeGo API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_parse_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-LoopWheeGo-Proxy-Token"],
)

protected_dependencies = [Depends(require_proxy_auth)]

app.include_router(routes.router, prefix="/routes", tags=["routes"], dependencies=protected_dependencies)
app.include_router(places.router, prefix="/places", tags=["places"], dependencies=protected_dependencies)
app.include_router(geocode.router, prefix="/geocode", tags=["geocode"], dependencies=protected_dependencies)


async def _probe(client: httpx.AsyncClient, name: str, url: str) -> bool:
    try:
        async with asyncio.timeout(2):
            response = await client.get(url)
            response.raise_for_status()
            if name == "search":
                return response.text.strip() == "OK"
            data = response.json()
            return isinstance(data, dict) and data.get("code") == "Ok" and bool(data.get("waypoints"))
    except (httpx.HTTPError, TimeoutError, ValueError):
        logger.warning("Health check failed for %s", name)
        return False


@app.get("/health")
async def health(response: Response) -> dict[str, str]:
    # Probe the configured engines directly, even during a fallback cooldown.
    urls = {
        "walk": os.getenv("OSRM_FOOT_URL", LOCAL_OSRM_FOOT_BASE_URL).rstrip("/") + "/nearest/v1/foot/103.8159,1.3138",
        "cycle": os.getenv("OSRM_BIKE_URL", LOCAL_OSRM_BIKE_BASE_URL).rstrip("/") + "/nearest/v1/bicycle/103.8159,1.3138",
        "search": os.getenv("NOMINATIM_BASE_URL", LOCAL_NOMINATIM_BASE_URL).rstrip("/") + "/status",
    }
    async with httpx.AsyncClient(trust_env=False, verify=TLS_CONTEXT) as client:
        results = await asyncio.gather(*(_probe(client, name, url) for name, url in urls.items()))
    if not all(results):
        response.status_code = 503
        return {"status": "unavailable"}
    return {"status": "ok"}
