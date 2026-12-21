"""Ordered block reconstruction from agent SSE events.

Shared by the text-chat streaming endpoints (``/api/chat/stream`` and
``/api/chat/stream/multipart``) and the voice WebSocket session
(``app/voice/session.py``) — both consume the SAME agent loop
(``run_agent_stream``) and must persist identical ``blocks`` structures.

Moved verbatim from ``app/api/chat.py`` (where it lived as the private
``_BlockBuilder``) so voice can reuse it without duplicating logic.

Block types:
  - thinking:  {type, content, duration}
  - text:      {type, content}
  - tool_call: {type, tool_call: {id, type, status, title, ...}}
  - error:     {type, content}
"""

import time


class BlockBuilder:
    """Reconstructs the ordered `blocks` array from SSE events.

    Both the /chat/stream and /chat/stream/multipart generate() functions
    (and the voice session's agent-turn task) use this to accumulate
    blocks in chronological order as the agent emits events. The
    resulting blocks list is persisted to the DB and also matches what
    the frontend reconstructs independently.

    Block types:
      - thinking: {type, content, duration}
      - text:     {type, content}
      - tool_call: {type, tool_call: {id, type, status, title, ...}}
      - error:    {type, content}
    """

    def __init__(self):
        self.blocks: list[dict] = []
        self._current_text: dict | None = None
        self._current_thinking: dict | None = None
        self._thinking_started_at: float | None = None
        self._tool_call_blocks: dict[str, dict] = {}  # tc_id -> block ref
        self.generation_duration: float = 0.0
        self.deliverables: list[dict] = []  # report/file deliverables for DB

    def apply_agent_event(self, parsed: dict) -> None:
        """Apply an agent stream event to the persisted message blocks."""
        event_type = parsed.get("event")

        if event_type == "thinking_start":
            self.on_thinking_start(parsed)

        if event_type == "thinking" and parsed.get("thinking"):
            self.on_thinking_token(parsed["thinking"])

        if event_type == "thinking_done" and parsed.get("thinkingDuration") is not None:
            self.on_thinking_done(parsed["thinkingDuration"])

        if event_type == "generation_done" and parsed.get("generationDuration") is not None:
            self.on_generation_done(parsed["generationDuration"])

        if event_type == "message" and (parsed.get("message") or {}).get("content"):
            self.on_message_token(parsed["message"]["content"])

        if event_type == "tool_call" and parsed.get("tool_call"):
            tc = parsed["tool_call"]
            if tc.get("status") == "running":
                self.on_tool_call_start(tc)
            else:
                updates = {k: v for k, v in tc.items() if k != "id"}
                self.on_tool_call_update(tc.get("id", ""), updates)

        if event_type == "rag_sources" and parsed.get("sources"):
            self.on_rag_sources(parsed.get("tool_call_id", ""), parsed["sources"])

        if event_type == "error" and parsed.get("error"):
            self.on_error(str(parsed["error"]))

    def _close_text(self):
        self._current_text = None

    def _close_thinking(self):
        self._current_thinking = None
        self._thinking_started_at = None

    def on_thinking_start(self, context: dict | None = None):
        """Open a new thinking block (closes any open text block)."""
        self._close_text()
        self._current_thinking = {"type": "thinking", "content": "", "duration": None}
        if context and context.get("agent") == "coder":
            self._current_thinking.update(
                {
                    key: context[key]
                    for key in ("agent", "model", "round", "parentId")
                    if context.get(key) is not None
                }
            )
        self._thinking_started_at = time.monotonic()
        self.blocks.append(self._current_thinking)

    def on_thinking_token(self, token: str):
        if self._current_thinking is not None:
            self._current_thinking["content"] += token

    def on_thinking_done(self, duration: float):
        if self._current_thinking is not None:
            self._current_thinking["duration"] = duration
        self._close_thinking()

    def finish_open_thinking(self) -> None:
        """Finalize a thinking block when a stream ends without thinking_done."""
        if self._current_thinking is None:
            return
        elapsed = (
            round(time.monotonic() - self._thinking_started_at)
            if self._thinking_started_at is not None
            else 0
        )
        self.on_thinking_done(max(0, elapsed))

    def on_message_token(self, token: str):
        """Append a text token. Opens a new text block if needed."""
        if self._current_thinking is not None:
            # thinking_done should have fired, but just in case
            self._close_thinking()
        if self._current_text is None:
            self._current_text = {"type": "text", "content": ""}
            self.blocks.append(self._current_text)
        self._current_text["content"] += token

    def on_tool_call_start(self, tc: dict):
        """Register a call once; repeated running frames update its progress."""
        tc_id = tc.get("id", "")
        if tc_id and tc_id in self._tool_call_blocks:
            self.on_tool_call_update(tc_id, {k: v for k, v in tc.items() if k != "id"})
            return
        self._close_text()
        self._close_thinking()
        tc_id = tc.get("id", "")
        block = {"type": "tool_call", "tool_call": dict(tc)}
        self.blocks.append(block)
        if tc_id:
            self._tool_call_blocks[tc_id] = block

    def on_tool_call_update(self, tc_id: str, updates: dict):
        """Update a call, or register a rejection/completion without a start."""
        block = self._tool_call_blocks.get(tc_id)
        if (
            block is None
            and tc_id
            and updates.get("type")
            and updates.get("status") in {"error", "completed", "warning"}
        ):
            self.on_tool_call_start({"id": tc_id, **updates})
            block = self._tool_call_blocks[tc_id]
        if block is not None:
            if (
                block["tool_call"].get("status") in {"completed", "error", "warning"}
                and updates.get("status") == "running"
            ):
                return  # A delayed progress frame must not revive a finished call.
            block["tool_call"].update(updates)
        # Extract deliverables from genResults (reports, presentations,
        # excel workbooks, etc.)
        gen_results = updates.get("genResults")
        if isinstance(gen_results, list):
            for gr in gen_results:
                if isinstance(gr, dict) and gr.get("type") in (
                    "report",
                    "presentation",
                    "excel",
                ):
                    # Add to the deliverables list for DB persistence
                    self.deliverables.append(
                        {
                            "type": gr.get("type", "report"),
                            "format": gr.get("format", "pdf"),
                            "filename": gr.get("filename", "report"),
                            "file_path": gr.get("file_path", ""),
                            "download_url": gr.get("download_url", ""),
                            "thumbnail_url": gr.get("thumbnail_url"),
                            "report_id": gr.get("report_id", ""),
                            "created_at": gr.get("created_at", int(time.time())),
                            **{
                                key: gr[key]
                                for key in ("artifact_id", "version")
                                if gr.get(key) is not None
                            },
                        }
                    )

    def on_rag_sources(self, tc_id: str, sources: list):
        """Attach RAG sources to a tool_call block by ID."""
        block = self._tool_call_blocks.get(tc_id)
        if block is not None:
            block["tool_call"]["sources"] = sources

    def on_generation_done(self, duration: float):
        self.generation_duration += duration

    def on_error(self, error: str):
        """Append an error block."""
        self._close_text()
        self.finish_open_thinking()
        self.blocks.append({"type": "error", "content": error})

    def replace_text(self, content: str):
        self._close_text()
        self.blocks[:] = [block for block in self.blocks if block.get("type") != "text"]
        if content:
            self.on_message_token(content)

    def get_text_content(self) -> str:
        """Concatenation of all text block contents (for the `content`
        column + tsvector search)."""
        return "".join(b.get("content", "") for b in self.blocks if b.get("type") == "text")

    def to_db_blocks(self) -> list[dict]:
        """Return the blocks list for DB persistence (strips any internal
        state). Called after the stream completes."""
        # Close any dangling open blocks
        return self.blocks
