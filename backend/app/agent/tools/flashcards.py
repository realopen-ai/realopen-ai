"""Native, opt-in learning artifact creation. No additional inference call."""

import json
from app.learn.notebooks import attach_generated
import logging
import time

from fastapi import HTTPException
from pydantic import ValidationError

from app.agent.base import BaseTool, ToolCall, ToolResult, ToolType
from app.db.session import async_session_factory
from app.services.chat.temporary import stage_learning_result
from app.learn.schemas import DeckInput
from app.learn.service import create_deck
from app.services.artifacts.refs import REFERENCE_SCHEMA, drop_invalid_sources

logger = logging.getLogger(__name__)


class CreateFlashcardDeckTool(BaseTool):
    name = "create_flashcard_deck"
    display_name = "Create flashcards"
    tool_type = ToolType.FLASHCARDS
    description = (
        "Create a flashcard deck and save it in Learn. Use it whenever the user asks for "
        "flashcards; cards written in chat cannot be studied. Honor the requested count, "
        "difficulty, language and answer detail; default to 10 accessible cards in the "
        "user's language. One concept per card: a short active-recall question and a "
        "concise answer. Do not give away answers or repeat questions. For a general "
        "topic, call this tool directly. Only when the cards are about the user's own "
        "documents, get the relevant sections with rag_search first, never a whole large "
        "document, and preserve its document/page/chunk IDs. After saving, return a brief "
        "summary, not the cards."
    )

    def get_parameters(self):
        return {
            "source_artifact": REFERENCE_SCHEMA,
            "title": {"type": "string", "maxLength": 200},
            "description": {"type": "string", "maxLength": 2000},
            "requested_count": {
                "type": "integer",
                "minimum": 1,
                "maximum": 100,
                "description": "Number of cards the user asked for. Omit if they gave none.",
            },
            "cards": {
                "type": "array",
                "minItems": 1,
                "maxItems": 100,
                "items": {
                    "type": "object",
                    "properties": {
                        "source_artifact": REFERENCE_SCHEMA,
                        "front": {"type": "string", "maxLength": 2000},
                        "back": {"type": "string", "maxLength": 4000},
                        "source_reference": {
                            "type": "string",
                            "description": "Optional page/chapter reference",
                            "maxLength": 500,
                        },
                        "source_page": {"type": "integer", "minimum": 1},
                        "source_chunk_id": {
                            "type": "string",
                            "description": "Optional chunk UUID from retrieval",
                        },
                    },
                    "required": ["front", "back"],
                    "additionalProperties": False,
                },
            },
            "source_document_id": {
                "type": "string",
                "description": "Optional document UUID returned by rag_search",
            },
        }

    def get_required_params(self):
        return ["title", "cards"]

    counted_items = ("cards", "front")

    def accepts(self, kwargs):
        try:
            DeckInput(title=kwargs["title"], cards=kwargs["cards"])
        except ValidationError:
            return False
        return True

    def normalize_arguments(self, kwargs):
        values = drop_invalid_sources(kwargs)
        # Pages and chunks describe the deck's document.
        orphaned = kwargs.get("source_document_id") and not values["source_document_id"]
        if isinstance(values.get("cards"), list):
            cards = []
            for card in values["cards"]:
                if isinstance(card, dict):
                    card = drop_invalid_sources(card)
                    if orphaned:
                        card.pop("source_page", None)
                        card.pop("source_chunk_id", None)
                cards.append(card)
            values["cards"] = cards
        return values

    async def execute(
        self,
        *,
        title,
        cards,
        description=None,
        source_document_id=None,
        conversation_id=None,
        **kwargs,
    ):
        started = time.time()
        call = ToolCall(
            id=f"tc-flashcards-{int(started * 1000)}",
            type=self.tool_type,
            name=self.name,
            title="Creating flashcards",
            started_at=started,
        )
        failure_kind = None
        try:
            body = DeckInput(
                title=title,
                cards=cards,
                description=description,
                source_document_id=source_document_id,
                source_conversation_id=conversation_id,
                source_artifact=kwargs.get("source_artifact"),
            )
            if not body.cards:
                raise ValueError("Provide at least one card")
            if temporary := kwargs.get("_temporary_chat"):
                return stage_learning_result(
                    temporary,
                    call,
                    body,
                    create_deck,
                    "flashcard_deck",
                    "deck_id",
                    card_count=len(body.cards),
                )
            async with async_session_factory() as db:
                deck = await create_deck(db, body)
                await attach_generated(db, conversation_id, "deck", deck.id)
                await db.commit()
                artifact = {
                    "type": "flashcard_deck",
                    "deck_id": str(deck.id),
                    "title": deck.title,
                    "card_count": len(body.cards),
                }
            call.gen_results = [artifact]
            call.status = "completed"
            output = json.dumps(
                {
                    **artifact,
                    "message": "Saved in Learn. The user can study via the deck card. Do not repeat the cards.",
                },
                ensure_ascii=False,
            )
        except (ValidationError, ValueError, HTTPException) as exc:
            failure_kind = (
                "execution"
                if isinstance(exc, HTTPException) and exc.status_code not in {400, 422}
                else "validation"
            )
            call.status = "error"
            if isinstance(exc, ValidationError):
                detail = "; ".join(
                    f"{'.'.join(map(str, error['loc']))}: {error['msg']}"
                    for error in exc.errors(include_input=False, include_url=False)[:5]
                )
            else:
                detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
            prefix = (
                "Invalid flashcards"
                if failure_kind == "validation"
                else "Could not save flashcards"
            )
            output = f"{prefix}: {detail}"
            call.error = output
        except Exception:
            logger.exception("Flashcard creation failed")
            call.status = "error"
            output = "Could not save flashcards. Try again later."
            call.error = output
        call.completed_at = time.time()
        call.output = output
        return ToolResult(call.status == "completed", output, call, failure_kind)
