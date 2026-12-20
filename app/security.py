import os
import secrets
from typing import Annotated

from fastapi import Header, HTTPException, status

PROXY_AUTH_HEADER = "X-LoopWheeGo-Proxy-Token"


def _api_proxy_secret() -> str:
    value = os.getenv("API_PROXY_SECRET", "").strip()
    if not value.isascii() or not value.isprintable() or value == "replace_with_a_long_random_secret":
        return ""
    return value


def validate_security_config() -> None:
    if not _api_proxy_secret():
        raise RuntimeError("Configure API_PROXY_SECRET with a unique printable ASCII secret.")


async def require_proxy_auth(
    proxy_token: Annotated[str | None, Header(alias=PROXY_AUTH_HEADER)] = None,
) -> None:
    expected = _api_proxy_secret()
    if not expected:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "API proxy authentication is not configured.")
    if not proxy_token or not proxy_token.isascii() or not secrets.compare_digest(proxy_token, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unauthorized API request.")
