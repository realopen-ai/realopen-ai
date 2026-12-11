"""Temporary branch promotion validates graph integrity before any writes."""

from types import SimpleNamespace
import uuid

import pytest
from app.services.chat.temporary_branches import validate_import_graph
from app.services.chat.temporary import TemporaryChat, Attachment


def node(ident, parent=None, tip=None, source=None, role="user"):
    return SimpleNamespace(
        client_id=ident,
        parent_client_id=parent,
        branch_leaf_client_id=tip,
        attachment_source_client_id=source,
        role=role,
    )


def test_valid_graph_preserves_hidden_branches_and_selected_leaf():
    nodes = [
        node("u", tip="a"),
        node("a", "u", role="assistant"),
        node("ub", tip="ab", source="u"),
        node("ab", "ub", role="assistant"),
    ]
    assert validate_import_graph(nodes, "ab") == "ab"
    assert validate_import_graph(nodes, None) == "ab"


@pytest.mark.parametrize(
    "nodes,leaf",
    [
        ([node("u"), node("u")], "u"),
        ([node("u"), node(None)], "u"),
        ([node("u", "missing")], "u"),
        ([node("u", "u")], "u"),
        ([node("u")], "missing"),
        ([node("u", tip="sibling"), node("sibling")], "sibling"),
        ([node("u", source="missing")], "u"),
        ([node("u"), node("a", "u", source="u", role="assistant")], "a"),
        ([node("a", role="assistant"), node("u", source="a")], "u"),
    ],
)
def test_invalid_graphs_are_rejected(nodes, leaf):
    with pytest.raises(ValueError):
        validate_import_graph(nodes, leaf)


def test_legacy_linear_import_remains_supported():
    assert validate_import_graph([node(None)], None) is None
    with pytest.raises(ValueError):
        validate_import_graph([node(None)], "missing")


def test_active_attachments_use_stable_message_ids_not_positions():
    session = TemporaryChat(uuid.uuid4())
    a = Attachment(uuid.uuid4(), "a.txt", b"a", False, 0, [], 1, message_id="branch-a")
    b = Attachment(uuid.uuid4(), "b.txt", b"b", False, 0, [], 1, message_id="branch-b")
    session.attachments = [a, b]
    session.active_message_ids = {"branch-b", "edited-b"}
    assert session.visible_attachments == [b]
    assert session.attachments == [a, b]
    session.active_message_ids = {"branch-a"}
    assert session.visible_attachments == [a]
