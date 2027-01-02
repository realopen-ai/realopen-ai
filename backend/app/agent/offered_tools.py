"""Keeps the tools of a chat the same from one message to the next.

The descriptions of the tools stand at the start of the prompt. A model that gets
the same start again can reuse what it has read; with other tools, or the same ones
in another order, it reads everything again. On a laptop that takes many seconds.

This is kept in memory only: after a restart nothing was read before either.
"""

from collections import OrderedDict

_MAX_CHATS = 200
# Tools beyond those of every message. More would cost more than they save.
_MAX_EXTRA = 8

_chats: OrderedDict[str, tuple[str, ...]] = OrderedDict()


def remember(conversation_id, names) -> None:
    """The tools, in their order, that the model last saw in this chat."""
    if not conversation_id:
        return
    key = str(conversation_id)
    _chats[key] = tuple(names)
    _chats.move_to_end(key)
    while len(_chats) > _MAX_CHATS:
        _chats.popitem(last=False)


def earlier(conversation_id) -> tuple[str, ...]:
    return _chats.get(str(conversation_id), ()) if conversation_id else ()


def ordered(names, always) -> list[str]:
    """Tools of every message first, so that all chats begin alike."""
    return sorted(names, key=lambda name: (name not in always, name))


def keep(needed: set[str], before, available, always) -> list[str]:
    """The tools to offer: those of *before* when they cover what is *needed*."""
    # Pages of a shortened result end with the message they were made for.
    before = [n for n in before if n in available and n != "read_tool_result"]
    if needed <= set(before) and len(set(before) - always) <= _MAX_EXTRA:
        return before
    return ordered(needed, always)
