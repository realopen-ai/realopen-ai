"""Branch edits preserve sibling histories and restore selected nested tips."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from app.services.chat import branches


def message(**changes):
    values = dict(
        id=uuid.uuid4(),
        role="user",
        content="original",
        parent_message_id=None,
        branch_leaf_message_id=uuid.uuid4(),
        attachment_source_message_id=None,
        model=None,
        blocks=[{"type": "selected_sources", "ids": []}],
        has_image=True,
        has_document=True,
        image_count=1,
        document_count=1,
    )
    values.update(changes)
    return SimpleNamespace(**values)


def conversation():
    return SimpleNamespace(
        id=uuid.uuid4(),
        active_leaf_message_id=uuid.uuid4(),
        summary="old branch summary",
        summary_at=object(),
        summary_embedding=[1],
        memory_watermark_message_id=uuid.uuid4(),
    )


def session(*rows):
    db = MagicMock()
    db.scalar = AsyncMock(side_effect=rows)
    db.flush = AsyncMock()
    db.execute = AsyncMock()
    return db


@pytest.mark.asyncio
async def test_edit_preserves_original_and_reuses_attachments_without_copying_files(monkeypatch):
    monkeypatch.setattr(branches, "get_stream", lambda _: None)
    conv = conversation()
    parent = uuid.uuid4()
    original = message(parent_message_id=parent)
    old_tip = original.branch_leaf_message_id
    db = session(conv, original)
    edited = await branches.edit_user_message(db, conv.id, original.id, "edited")
    assert edited.id != original.id
    assert edited.content == "edited"
    assert edited.parent_message_id == parent
    assert edited.attachment_source_message_id == original.id
    assert edited.has_image and edited.has_document
    assert edited.blocks == original.blocks
    assert original.content == "original" and original.branch_leaf_message_id == old_tip
    assert conv.active_leaf_message_id == edited.id
    assert conv.summary is None and conv.summary_embedding is None
    assert conv.memory_watermark_message_id is None
    db.add.assert_called_once_with(edited)
    db.delete.assert_not_called()


@pytest.mark.asyncio
async def test_reediting_keeps_original_attachment_lineage(monkeypatch):
    monkeypatch.setattr(branches, "get_stream", lambda _: None)
    conv = conversation()
    source_id = uuid.uuid4()
    original = message(attachment_source_message_id=source_id)
    edited = await branches.edit_user_message(
        session(conv, original), conv.id, original.id, "third version"
    )
    assert edited.attachment_source_message_id == source_id


@pytest.mark.parametrize("content,status", [("  ", 400), ("original", 409)])
@pytest.mark.asyncio
async def test_invalid_edit_leaves_transcript_unchanged(monkeypatch, content, status):
    monkeypatch.setattr(branches, "get_stream", lambda _: None)
    conv, original = conversation(), message()
    old_tip = conv.active_leaf_message_id
    db = session(conv, original)
    with pytest.raises(HTTPException) as error:
        await branches.edit_user_message(db, conv.id, original.id, content)
    assert error.value.status_code == status
    assert conv.active_leaf_message_id == old_tip and original.content == "original"
    db.add.assert_not_called()


@pytest.mark.asyncio
async def test_switch_restores_nested_tip_without_changing_sibling_tip(monkeypatch):
    monkeypatch.setattr(branches, "get_stream", lambda _: None)
    conv, source, target = conversation(), message(), message()
    old_tip = source.branch_leaf_message_id
    db = session(conv, source, target)
    await branches.select_user_branch(db, conv.id, source.id, target.id)
    assert conv.active_leaf_message_id == target.branch_leaf_message_id
    assert source.branch_leaf_message_id == old_tip
    assert conv.summary is None
    db.add.assert_not_called()
    db.delete.assert_not_called()


@pytest.mark.parametrize("kind", ["edit", "select"])
@pytest.mark.asyncio
async def test_busy_conversation_cannot_be_edited_or_switched(monkeypatch, kind):
    monkeypatch.setattr(branches, "get_stream", lambda _: SimpleNamespace(done=False))
    conv = conversation()
    db = session(conv)
    with pytest.raises(HTTPException) as error:
        if kind == "edit":
            await branches.edit_user_message(db, conv.id, uuid.uuid4(), "changed")
        else:
            await branches.select_user_branch(db, conv.id, uuid.uuid4(), uuid.uuid4())
    assert error.value.status_code == 409
    db.add.assert_not_called()


@pytest.mark.asyncio
async def test_inactive_source_and_non_sibling_target_are_rejected(monkeypatch):
    monkeypatch.setattr(branches, "get_stream", lambda _: None)
    conv, source = conversation(), message()
    with pytest.raises(HTTPException) as error:
        await branches.edit_user_message(session(conv, None), conv.id, source.id, "changed")
    assert error.value.status_code == 404
    with pytest.raises(HTTPException) as error:
        await branches.select_user_branch(
            session(conv, source, None), conv.id, source.id, uuid.uuid4()
        )
    assert error.value.status_code == 404


@pytest.mark.asyncio
async def test_prompt_versions_group_only_siblings_and_keep_order():
    parent = uuid.uuid4()
    root_a, root_b = message(), message(content="root edit")
    child_a, child_b = (
        message(parent_message_id=parent),
        message(parent_message_id=parent, content="child edit"),
    )
    db = session()
    db.execute.return_value = SimpleNamespace(
        scalars=lambda: SimpleNamespace(all=lambda: [root_a, root_b, child_a, child_b])
    )
    versions = await branches.prompt_versions(db, uuid.uuid4(), [root_a, child_b])
    assert [item["id"] for item in versions[str(root_a.id)]] == [str(root_a.id), str(root_b.id)]
    assert [item["id"] for item in versions[str(child_b.id)]] == [str(child_a.id), str(child_b.id)]
