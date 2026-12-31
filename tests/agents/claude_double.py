"""A stand-in for Claude's HTTP API, for tests only. The real SDK talks to it.

Each agent gets a list of replies. A reply is a dict (structured output), a `Text`, or a stop reason such as
`"refusal"`. The last reply repeats, so a loop that never stops shows up as a loop.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field

import anthropic
import httpx2
from rag import prompts
from rag.claude import Budget, Call, Claude

APPROVE = {"reason": "Fine.", "approved": True}
REJECT = {"reason": "The limit of 30 days is missing.", "approved": False}

_AGENTS = {
    prompts.ROUTER: "router", prompts.GRADER: "grader", prompts.WRITER: "writer",
    **{text: f"judge-{name}" for name, text in prompts.JUDGES.items()},
}  # fmt: skip


@dataclass(frozen=True)
class Text:
    """Text blocks, each with the evidence it cites: `(text, [(evidence index, first line, end line)])`."""

    blocks: tuple[tuple[str, tuple[tuple[int, int, int], ...]], ...]
    source: str = ""


def cited(text: str, evidence: int = 0, first: int = 0, end: int = 1, source: str = "") -> Text:
    """`source` replaces the name of the cited document with a false one."""
    return Text(((text, ((evidence, first, end),)),), source)


@dataclass
class FakeClaude:
    replies: dict[str, list]
    requests: list[tuple[str, dict]] = field(default_factory=list)
    calls: list[Call] = field(default_factory=list)
    models_status: int = 200
    on_request: Callable[[str, dict], httpx2.Response | None] = lambda _agent, _body: None

    def sent_to(self, agent: str) -> list[dict]:
        return [body for name, body in self.requests if name == agent]

    def sdk(self) -> anthropic.Anthropic:
        http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(self._handle))
        return anthropic.Anthropic(api_key="test", http_client=http)

    def client(self, budget: Budget | None = None) -> Claude:
        return Claude(self.sdk(), budget or Budget(), self.calls.append)

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.path.startswith("/v1/models/"):
            name = request.url.path.rsplit("/", 1)[1]
            model = {"id": name, "type": "model", "display_name": name, "created_at": "2026-01-01T00:00:00Z"}
            return httpx2.Response(self.models_status, json=model)
        body = json.loads(request.content)
        agent = _AGENTS[body["system"]]
        turn = len(self.sent_to(agent))
        self.requests.append((agent, body))
        if response := self.on_request(agent, body):
            return response
        queue = self.replies[agent]
        reply = queue[min(turn, len(queue) - 1)]
        stop, content = "end_turn", []
        if isinstance(reply, str):
            stop = reply
        elif isinstance(reply, dict):
            usual = {"request": "none", "products": []} if agent == "router" else {}
            content = [{"type": "text", "text": json.dumps(usual | reply)}]
        else:
            content = [self._block(body, text, places, reply.source) for text, places in reply.blocks]
        return httpx2.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant", "model": body["model"], "content": content,
            "stop_reason": stop, "stop_sequence": None,
            "usage": {"input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": 0,
                      "cache_creation_input_tokens": 0},
        })  # fmt: skip

    @staticmethod
    def _block(body: dict, text: str, places: tuple[tuple[int, int, int], ...], source: str) -> dict:
        results = [block for block in body["messages"][0]["content"] if block["type"] == "search_result"]
        citations = []
        for index, first, end in places:
            found = results[index] if index < len(results) else {"source": "made-up", "title": "Made up", "content": []}
            quote = " ".join(line["text"] for line in found["content"][first:end])
            citations.append({
                "type": "search_result_location", "search_result_index": index, "source": source or found["source"],
                "title": found["title"], "cited_text": quote, "start_block_index": first, "end_block_index": end,
            })  # fmt: skip
        return {"type": "text", "text": text, "citations": citations or None}
