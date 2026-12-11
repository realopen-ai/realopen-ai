"""Validate an explicitly saved in-memory transcript tree before persisting it."""

GRAPH_FIELDS = {
    "client_id",
    "parent_client_id",
    "branch_leaf_client_id",
    "attachment_source_client_id",
}


def validate_import_graph(messages, active_leaf):
    if not any(message.client_id is not None for message in messages):
        if active_leaf is not None:
            raise ValueError("An active branch requires message IDs")
        return None
    nodes = {}
    for message in messages:
        ident = message.client_id
        if not ident or ident in nodes:
            raise ValueError("Message IDs must be present and unique")
        if message.parent_client_id is not None and message.parent_client_id not in nodes:
            raise ValueError("Parents must precede their children")
        nodes[ident] = message
    active_leaf = active_leaf or messages[-1].client_id
    if active_leaf not in nodes:
        raise ValueError("Active branch not found")
    for ident, message in nodes.items():
        source = message.attachment_source_client_id
        if source is not None and (
            source not in nodes or nodes[source].role != "user" or message.role != "user"
        ):
            raise ValueError("Attachment source must be a user message in this chat")
        tip = message.branch_leaf_client_id
        if tip is not None:
            if message.role != "user" or tip not in nodes:
                raise ValueError("Invalid branch tip")
            current = tip
            while current is not None and current != ident:
                current = nodes[current].parent_client_id
            if current != ident:
                raise ValueError("Branch tip must descend from its prompt")
    return active_leaf
