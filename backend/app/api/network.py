"""Whether other devices of the network may open the app (Docker version).

The host runtime does the change: it can reach Docker, the app cannot.
"""

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import settings
from app.services.sandbox import host

router = APIRouter()
_CLOSED = {"available": False, "open": False, "addresses": [], "changing": False, "error": ""}


class NetworkAccess(BaseModel):
    model_config = {"extra": "forbid", "strict": True}
    open: bool


@router.get("/network-access")
async def network_access() -> dict:
    if settings.REALOPEN_RUNTIME == "native":
        return _CLOSED  # listens on this computer only
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(f"{host.base_url()}/v1/network-access")
            response.raise_for_status()
            return {**_CLOSED, **response.json()}
    except (httpx.HTTPError, ValueError):
        return _CLOSED  # no host runtime, or one from before an update


@router.put("/network-access", status_code=202)
async def change_network_access(choice: NetworkAccess) -> dict:
    if settings.REALOPEN_RUNTIME == "native":
        raise HTTPException(409, "Network access can only be changed in the Docker version.")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                f"{host.base_url()}/v1/network-access", json=choice.model_dump()
            )
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(503, "The network access could not be changed.") from exc
