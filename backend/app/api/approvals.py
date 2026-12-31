"""The user's answers to actions that wait for approval."""

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.services import approvals

router = APIRouter()


class Answer(BaseModel):
    model_config = {"extra": "forbid", "strict": True}
    decision: Literal["once", "always", "denied"]


@router.get("/approvals/always")
async def always_allowed_actions() -> dict:
    return {"actions": await approvals.list_always()}


@router.delete("/approvals/always/{ident}", status_code=204)
async def ask_again(ident: str) -> None:
    if not await approvals.forget_always(ident):
        raise HTTPException(404, "This action is not always allowed.")


@router.post("/approvals/{ident}", status_code=204)
async def answer_question(ident: str, body: Answer) -> None:
    if not await approvals.answer(ident, body.decision):
        raise HTTPException(404, "This question is no longer open.")
