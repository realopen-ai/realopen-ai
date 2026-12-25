"""Standalone quiz creation; application owns identity and grading."""

import json
import logging
import time
import uuid

from fastapi import HTTPException
from pydantic import ValidationError

from app.agent.base import BaseTool, ToolCall, ToolResult, ToolType
from app.services.artifacts.refs import drop_invalid_sources
from app.db.session import async_session_factory
from app.services.chat.temporary import stage_learning_result
from app.learn.quizzes import QuizInput, QUESTION_SCHEMA, save_quiz, split_joined_options
from app.learn.quiz_sources import (
    drop_remembered_links,
    validate_web_sources,
    grounding_summary,
    QuizCitationError,
)
from app.prompts import format_prompt
from app.learn.notebooks import attach_generated

logger = logging.getLogger(__name__)

LINKS_LEFT_OUT = "Source links left out because their pages were not opened: {}. Do not cite them."


class CreateQuizTool(BaseTool):
    name = "create_quiz"
    display_name = "Create quiz"
    tool_type = ToolType.QUIZZES
    description = format_prompt(
        "quiz_tool", writing_guidance=format_prompt("quiz_writing")
    ).strip()

    def get_parameters(self):
        return {
            "title": {"type": "string", "maxLength": 200},
            "description": {"type": "string", "maxLength": 2000},
            "requested_count": {
                "type": "integer",
                "minimum": 1,
                "maximum": 20,
                "description": "Number of questions the user asked for. Omit if they gave none.",
            },
            "questions": {
                "type": "array",
                "minItems": 1,
                "maxItems": 20,
                "items": QUESTION_SCHEMA,
            },
        }

    def get_required_params(self):
        return ["title", "questions"]

    counted_items = ("questions", "prompt")

    def accepts(self, kwargs):
        try:
            QuizInput(title=kwargs["title"], questions=kwargs["questions"])
        except ValidationError:
            return False
        return True

    def normalize_arguments(self, kwargs):
        values = dict(kwargs)
        if isinstance(values.get("questions"), list):
            questions = []
            for question in values["questions"]:
                if isinstance(question, dict):
                    question = split_joined_options(question)
                    document = question.get("source_document_id")
                    question = drop_invalid_sources(question)
                    if document and not question["source_document_id"]:
                        question.pop("source_page", None)
                        question.pop("source_chunk_id", None)
                questions.append(question)
            values["questions"] = questions
        return values

    async def execute(
        self,
        *,
        title,
        questions,
        description="",
        conversation_id=None,
        _evidence=(),
        **kwargs,
    ):
        call = ToolCall(
            id=f"tc-quiz-{uuid.uuid4()}",
            type=self.tool_type,
            name=self.name,
            title="Creating quiz",
            started_at=time.time(),
        )
        failure_kind = None
        validation_issues = None
        try:
            # Some local models double-encode structured tool arguments.
            # Decode only valid JSON; the same Question validation still applies.
            if isinstance(questions, str):
                questions = json.loads(questions)
            body = QuizInput(
                title=title,
                description=description,
                questions=questions,
                source_conversation_id=conversation_id,
            )
            dropped = drop_remembered_links(body.questions, _evidence)
            validate_web_sources(body.questions, _evidence)
            if temporary := kwargs.get("_temporary_chat"):
                return stage_learning_result(
                    temporary,
                    call,
                    body,
                    save_quiz,
                    "quiz",
                    "quiz_id",
                    question_count=len(body.questions),
                )
            async with async_session_factory() as db:
                quiz = await save_quiz(db, body)
                await attach_generated(db, conversation_id, "quiz", quiz.id)
                await db.commit()
                artifact = {
                    "type": "quiz",
                    "quiz_id": str(quiz.id),
                    "title": quiz.title,
                    "question_count": len(quiz.questions),
                }
            call.gen_results = [artifact]
            call.status = "completed"
            output = json.dumps(
                {
                    **artifact,
                    "grounding": grounding_summary(body.questions),
                    **({"links_left_out": LINKS_LEFT_OUT.format(dropped)} if dropped else {}),
                    "message": "Saved in Learn. Do not reveal questions or the answer key in chat.",
                },
                ensure_ascii=False,
            )
        except (ValidationError, ValueError, HTTPException) as exc:
            if isinstance(exc, QuizCitationError):
                validation_issues = exc.issues
            if isinstance(exc, ValidationError):
                validation_issues = [
                    {"path": list(error["loc"]), "message": error["msg"]}
                    for error in exc.errors(include_input=False, include_url=False)
                ]
            failure_kind = (
                "execution"
                if isinstance(exc, HTTPException) and exc.status_code not in {400, 422}
                else "validation"
            )
            call.status = "error"
            prefix = (
                "Invalid quiz"
                if failure_kind == "validation"
                else "Could not save quiz"
            )
            output = (
                prefix
                + ": "
                + (
                    "; ".join(
                        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                        for error in exc.errors(include_input=False, include_url=False)[
                            :3
                        ]
                    )
                    if isinstance(exc, ValidationError)
                    else str(exc.detail if isinstance(exc, HTTPException) else exc)
                )
            )
            call.error = output
        except Exception:
            logger.exception("Quiz creation failed")
            call.status = "error"
            output = "Could not save quiz. Try again later."
            call.error = output
        call.output, call.completed_at = output, time.time()
        return ToolResult(
            call.status == "completed", output, call, failure_kind, validation_issues
        )
