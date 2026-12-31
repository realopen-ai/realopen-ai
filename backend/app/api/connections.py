"""Services the user connects, whose tools the agent can use."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from app.services.connections import store
from app.services.connections.client import DEFAULT_HEADER, ConnectionProblem

router = APIRouter()

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Header = Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)]
Key = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8192)]


class NewConnection(BaseModel):
    model_config = {"extra": "forbid"}
    name: Name
    url: str = Field(max_length=2048)
    key: Key | None = None
    key_header: Header = DEFAULT_HEADER


class Changes(BaseModel):
    model_config = {"extra": "forbid"}
    name: Name | None = None
    enabled: bool | None = None


class NewKey(BaseModel):
    model_config = {"extra": "forbid"}
    key: Key | None
    key_header: Header = DEFAULT_HEADER


class Permission(BaseModel):
    model_config = {"extra": "forbid"}
    tools: list[str] = Field(min_length=1, max_length=500)
    permission: Literal["ask", "allowed", "off"]


async def _answer(action):
    try:
        return await action
    except LookupError as error:
        raise HTTPException(404, "Connection not found.") from error
    except store.ToolsChanged as error:
        raise HTTPException(409, "These tools have changed. Look at them again.") from error
    except ConnectionProblem as problem:
        raise HTTPException(400, str(problem)) from problem


@router.get("/connections")
async def list_connections() -> dict:
    return {"connections": await store.list_all()}


@router.post("/connections", status_code=201)
async def add_connection(body: NewConnection) -> dict:
    return await _answer(store.add(body.name, body.url, body.key_header, body.key))


@router.patch("/connections/{ident}")
async def change_connection(ident: UUID, body: Changes) -> dict:
    return await _answer(store.update(ident, body.model_dump(exclude_none=True)))


@router.put("/connections/{ident}/key")
async def change_key(ident: UUID, body: NewKey) -> dict:
    return await _answer(store.change_key(ident, body.key_header, body.key))


@router.post("/connections/{ident}/check")
async def check_connection(ident: UUID) -> dict:
    return await _answer(store.check(ident))


@router.put("/connections/{ident}/permission")
async def set_permission(ident: UUID, body: Permission) -> dict:
    return await _answer(store.set_permission(ident, body.tools, body.permission))


@router.delete("/connections/{ident}", status_code=204)
async def remove_connection(ident: UUID) -> None:
    await _answer(store.remove(ident))
