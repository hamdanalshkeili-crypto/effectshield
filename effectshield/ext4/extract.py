"""EXT4 extraction: one chat call per (document, repetition), strictly validated.

Not an agent campaign: no tools, no simulator, no safeguard. The client is the project's
OpenAI-compatible client (``agent/client.py``) with the tool fields removed from the request
body (``PlainChatClient``), or ``MockDocLLM`` for tests and plumbing checks (MOCK, NOT RESULTS).

Output: one JSON line per call (``extraction.jsonl``) with the raw reply, the validated rules,
the per-rule validation errors, and the identity of prompt, schema, source text and endpoint.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from effectshield.agent.client import LLMClient, LLMError, LLMRequest, LLMResponse, OpenAIChatClient
from effectshield.ext4 import prompt as P
from effectshield.ext4 import schema as S
from effectshield.ext4.sources import Source

_DOC_ID_RE = re.compile(r"^DOCUMENT_ID: (\S+)$", re.MULTILINE)


class PlainChatClient(OpenAIChatClient):
    """``OpenAIChatClient`` for a plain (tool-less) chat completion."""

    def build_body(self, request: LLMRequest) -> dict[str, Any]:
        body = super().build_body(request)
        body.pop("tools", None)
        body.pop("tool_choice", None)
        return body


class MockDocLLM:
    """Offline stand-in: returns a fixed reply per document id (MOCK, NOT RESULTS).

    ``replies`` maps a document id to the reply text (or to a JSON-able object, which is
    serialised); a document without an entry gets ``{"rules": []}``.
    """

    def __init__(self, replies: Mapping[str, Any], *, model: str = "mock-ext4") -> None:
        self.replies = dict(replies)
        self.model = model
        self.requests: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        user = str(request.messages[-1].get("content", ""))
        m = _DOC_ID_RE.search(user)
        doc_id = m.group(1) if m else ""
        reply = self.replies.get(doc_id, {"rules": []})
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return LLMResponse(
            tool_calls=(), content=text, latency_ms=0.0, model=self.model, finish_reason="stop"
        )

    def describe(self) -> dict[str, Any]:
        return {"endpoint": {"kind": "mock", "model": self.model}}


def extract_one(client: LLMClient, src: Source, *, rep: int, seed: int | None) -> dict[str, Any]:
    """Run one extraction call and return its record (never raises on model output)."""
    rec: dict[str, Any] = {
        "schema_version": S.SCHEMA_VERSION,
        "prompt_version": P.PROMPT_VERSION,
        "prompt_sha256": P.prompt_sha256(),
        "doc_id": src.id,
        "excerpt_sha256": src.excerpt_sha256,
        "rep": rep,
        "seed": seed,
    }
    req = LLMRequest(messages=P.render(src.id, src.text), tools=(), seed=seed, step=rep)
    try:
        resp = client.complete(req)
    except LLMError as e:
        rec.update(status="llm_error", error=str(e), rules=[], rule_errors=[], n_listed=0)
        return rec
    rec.update(
        raw_content=resp.content,
        finish_reason=resp.finish_reason,
        usage=dict(resp.usage),
        latency_ms=resp.latency_ms,
        model=resp.model,
        response_id=resp.response_id,
        system_fingerprint=resp.system_fingerprint,
    )
    try:
        parsed = S.parse_reply(resp.content)
    except S.SchemaError as e:
        rec.update(status="invalid_reply", error=str(e), rules=[], rule_errors=[], n_listed=0)
        return rec
    rec.update(
        status="ok",
        error=None,
        n_listed=parsed.n_listed,
        rules=[r.to_json() for r in parsed.rules],
        rule_errors=[{"index": i, "error": msg} for i, msg in parsed.rule_errors],
    )
    return rec


def run_extraction(
    client: LLMClient,
    sources: Sequence[Source],
    out_path: Path,
    *,
    reps: int = 1,
    seed: int | None = 0,
) -> list[dict[str, Any]]:
    """All documents x ``reps``; writes ``out_path`` (JSON lines) and returns the records.
    Every repetition uses the same seed: repetitions measure serving nondeterminism."""
    if reps < 1:
        raise ValueError("reps must be >= 1")
    records: list[dict[str, Any]] = []
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        for rep in range(reps):
            for src in sources:
                rec = extract_one(client, src, rep=rep, seed=seed)
                records.append(rec)
                f.write(json.dumps(rec, sort_keys=True, ensure_ascii=False) + "\n")
                f.flush()
    return records


def load_records(path: Path) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
