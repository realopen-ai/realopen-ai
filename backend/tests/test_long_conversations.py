"""A conversation keeps its latest messages, however long it is."""

import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import Conversation, Message
from app.services.chat import conversations
from test_flashcards import AsyncAdapter

COUNT = 230


@pytest.fixture
def chat():
    engine = create_engine("sqlite://")
    Conversation.metadata.create_all(engine, tables=[Conversation.__table__, Message.__table__])
    with Session(engine, expire_on_commit=False) as session:
        conv = Conversation(id=uuid.uuid4(), title="Long")
        session.add(conv)
        session.flush()
        start, parent, ids = datetime(2026, 1, 1), None, []
        for i in range(COUNT):
            row = Message(
                id=uuid.uuid4(),
                conversation_id=conv.id,
                role="assistant" if i % 2 else "user",
                content=f"message {i}",
                parent_message_id=parent,
                completion_status="completed",
                created_at=start + timedelta(minutes=i),
            )
            session.add(row)
            session.flush()
            parent = row.id
            ids.append(row.id)
        conv.active_leaf_message_id = parent
        session.commit()
        yield AsyncAdapter(session), conv.id, ids
    engine.dispose()


@pytest.mark.asyncio
async def test_a_long_conversation_opens_whole(chat):
    db, conv_id, _ = chat
    rows = await conversations.get_messages(db, conv_id)
    assert [row.content for row in rows] == [f"message {i}" for i in range(COUNT)]


@pytest.mark.asyncio
async def test_a_limit_keeps_the_latest_messages_in_order(chat):
    db, conv_id, _ = chat
    rows = await conversations.get_messages(db, conv_id, limit=50)
    assert [row.content for row in rows] == [f"message {i}" for i in range(COUNT - 50, COUNT)]


@pytest.mark.asyncio
async def test_a_late_answer_can_be_written_again(chat):
    db, conv_id, ids = chat
    context, source = await conversations.prepare_regeneration(db, conv_id, ids[-1])
    assert source == ids[-2]
    assert context[-1] == {"role": "user", "content": f"message {COUNT - 2}"}
