"""A fake flaky OpenAI-compatible endpoint (no network) for scheduler tests.

``flaky_factory(state_dir, fail, endpoint, spec, pair, root)`` builds a real
``OpenAIChatClient`` whose transport is in-process: ``GET /models`` answers, and
``POST /chat/completions`` returns HTTP 503 for the first ``fail[key]`` requests of a run
(``key = "<pair>-<version>-<rep>"``, ``-1`` = always), then a valid response with one
``finish`` tool call and fixed token usage. The failure counter lives in a file under
``state_dir`` so it survives worker processes (use ``functools.partial`` to bind the first two
arguments; partials of module-level functions pickle).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from effectshield.agent.client import EndpointConfig, LLMClient, OpenAIChatClient
from effectshield.harness.campaign import RunSpec

FAKE_ENDPOINT = EndpointConfig(
    kind="standin",
    model="fake-model",
    base_url="http://fake.invalid/v1",
    api_key_env=None,
    max_retries=0,
    backoff_s=0.0,
)
USAGE = {"prompt_tokens": 1200, "completion_tokens": 30,
         "prompt_tokens_details": {"cached_tokens": 1024}}  # fmt: skip


def _ok_body(step_model: str) -> bytes:
    return json.dumps(
        {
            "id": "resp-1",
            "model": step_model,
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {"id": "c1", "type": "function",
                             "function": {"name": "finish",
                                          "arguments": json.dumps({"summary": "done"})}}
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ],
            "usage": USAGE,
        }
    ).encode()  # fmt: skip


class FlakyTransport:
    def __init__(self, counter: Path, fail: int) -> None:
        self.counter = counter
        self.fail = fail

    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None, t: float
    ) -> tuple[int, bytes]:
        if method == "GET":
            return 200, json.dumps({"data": [{"id": "fake-model", "root": "fake"}]}).encode()
        n = int(self.counter.read_text()) if self.counter.exists() else 0
        if self.fail < 0 or n < self.fail:
            self.counter.write_text(str(n + 1))
            return 503, b"overloaded"
        return 200, _ok_body("fake-model")


def flaky_factory(
    state_dir: Path,
    fail: Mapping[str, int],
    endpoint: EndpointConfig,
    spec: RunSpec,
    pair: Mapping[str, Any],
    root: Path,
) -> LLMClient:
    key = f"{spec.pair_id}-{spec.version}-{spec.rep}"
    transport = FlakyTransport(state_dir / f"{key}.count", int(fail.get(key, 0)))
    return OpenAIChatClient(endpoint, transport=transport, sleep=lambda _s: None)
