"""Services the user connects, whose tools the agent can use."""

import logging
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field, StringConstraints

from app.services.connections import sign_in, store
from app.services.connections.client import DEFAULT_HEADER, ConnectionProblem


class _WithoutAnswers(logging.Filter):
    """The address that ends a sign-in contains a code, which no log should keep."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not any(
            isinstance(part, str) and part.startswith(sign_in.PATH) for part in record.args or ()
        )


logging.getLogger("uvicorn.access").addFilter(_WithoutAnswers())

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


class SignInAgain(BaseModel):
    model_config = {"extra": "forbid"}
    origin: str = Field(max_length=200)  # where the user's browser has the app open
    language: Literal["en", "fr", "ar"] = "en"


class NewSignIn(SignInAgain):
    name: Name
    url: str = Field(max_length=2048)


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
async def add_connection(body: NewConnection, response: Response) -> dict:
    added = await _answer(store.add(body.name, body.url, body.key_header, body.key))
    if "sign_in" in added:
        response.status_code = 200  # nothing was added yet
    return added


def _started(item: sign_in.SignIn) -> dict:
    address = item.address if item.code else f"{sign_in.PATH}/{item.id}/open"
    return {"id": item.id, "site": item.site, "open": address, "code": item.code}


@router.post("/connections/sign-in")
async def start_sign_in(body: NewSignIn) -> dict:
    return _started(await _answer(store.start_sign_in(body.name, body.url, body.origin, body.language)))


@router.post("/connections/{ident}/sign-in")
async def start_sign_in_again(ident: UUID, body: SignInAgain) -> dict:
    return _started(await _answer(store.start_sign_in_again(ident, body.origin, body.language)))


@router.get("/connections/sign-in/{ident}")
async def sign_in_state(ident: str) -> dict:
    try:
        item = sign_in.find(ident)
    except LookupError:
        return {"state": "failed", "error": sign_in.EXPIRED}
    await store.follow_sign_in(item)
    if item.error:
        return {"state": "failed", "error": item.error}
    if item.result:
        return {"state": "done", "connection": item.result}
    return {"state": "waiting"}


@router.delete("/connections/sign-in/{ident}", status_code=204)
async def leave_sign_in(ident: str) -> None:
    sign_in.drop(ident)


def _cookie(ident: str) -> str:
    return f"sign_in_{ident[:12]}"


@router.get("/connections/sign-in/{ident}/open", include_in_schema=False)
async def open_sign_in(ident: str, request: Request) -> Response:
    """Marks the browser before it leaves: only that one may bring the answer."""
    try:
        item = sign_in.find(ident)
        if item.code:
            raise LookupError  # nothing to come back from
    except LookupError:
        return _page(False, _browser_language(request))
    response = RedirectResponse(item.address, 303, headers=_PRIVATE)
    response.set_cookie(
        _cookie(ident),
        item.browser,
        max_age=sign_in.LIFETIME_SECONDS,
        path=sign_in.PATH,
        httponly=True,
        samesite="lax",  # sent when the service brings the user back
    )
    return response


@router.get("/connections/sign-in/{issuer_hash}/callback", include_in_schema=False)
async def finish_sign_in(issuer_hash: str, request: Request, state: str = "") -> Response:
    try:
        item = sign_in.find_answered(state)
        browser = request.cookies[_cookie(item.id)]
    except LookupError:  # also a cookie that is missing
        return _page(False, _browser_language(request))
    await store.finish_sign_in(item, browser, issuer_hash, request.url.query)
    return _page(not item.error, item.language)


_PRIVATE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


_PAGES = {
    "en": (
        ("Signed in", "You can close this page and go back to RealOpen-AI."),
        ("Sign-in failed", "Close this page and start again in RealOpen-AI."),
    ),
    "fr": (
        ("Vous êtes connecté", "Vous pouvez fermer cette page et revenir à RealOpen-AI."),
        ("La connexion a échoué", "Fermez cette page et recommencez dans RealOpen-AI."),
    ),
    "ar": (
        ("تم تسجيل الدخول", "يمكنك إغلاق هذه الصفحة والعودة إلى RealOpen-AI."),
        ("فشل تسجيل الدخول", "أغلق هذه الصفحة وابدأ من جديد في RealOpen-AI."),
    ),
}


def _browser_language(request: Request) -> str:
    wanted = request.headers.get("accept-language", "")[:2].lower()
    return wanted if wanted in _PAGES else "en"


def _page(done: bool, language: str) -> HTMLResponse:
    """The last thing the browser shows. The app itself goes on, and says why it failed."""
    title, text = _PAGES[language][0 if done else 1]
    return HTMLResponse(
        f"<!doctype html><html lang={language} dir={'rtl' if language == 'ar' else 'ltr'}>"
        "<meta charset=utf-8><meta name=viewport content='width=device-width'>"
        "<meta name=color-scheme content='light dark'>"
        f"<title>{title}</title><style>body{{font:16px/1.5 system-ui;max-width:26rem;"
        "margin:20vh auto;padding:0 1.5rem}h1{font-size:1.25rem}</style>"
        f"<h1>{title}</h1><p>{text}</p>",
        200 if done else 400,
        {
            **_PRIVATE,
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
        },
    )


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
