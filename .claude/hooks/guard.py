"""Blocks shell commands that this project never allows an agent to run.

A guardrail against mistakes, not a sandbox: a determined caller can evade text matching.
"""

import json
import re
import sys

START = r"(?:^|[;&|(\n])\s*(?:(?:sudo|command|env|\w+=\S*)\s+)*"
ARGS = r"[^;&|\n]*?\s"

RULES = [
    (
        START + rf"(?:tofu|terraform)\s(?:{ARGS})?(?:apply|destroy|import)\b",
        "this project never changes real infrastructure",
    ),
    (START + r"aws\s", "this project never calls a real AWS account"),
    (START + r"flux\s+bootstrap\b", "this project never bootstraps a real cluster"),
    (
        START + rf"git\s(?:{ARGS})?push\s(?:{ARGS})?(?:--force\S*|-f)\b",
        "history on the remote is never rewritten",
    ),
    (
        START + rf"git\s(?:{ARGS})?(?:commit|push)\s(?:{ARGS})?--no-verify\b",
        "Git hooks are never skipped",
    ),
    (
        r"(?:^|[\s\"'=<@/])(?:secrets/[\w.-]+|\.env(?!\.example)(?:\.\w+)?)(?=$|[\s\"';&|)])",
        "secret files belong to the owner",
    ),
]
CLUSTER_WRITE = re.compile(
    START + r"(?:kubectl|helm)\s(?=[^;&|\n]*\b(?:apply|create|delete|patch|replace|install|upgrade|uninstall|rollback)\b)"
    r"(?P<args>[^;&|\n]*)"
)
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?\n\s*\2(?=\n|$)", re.DOTALL)


def blocked_reason(command: str) -> str | None:
    command = HEREDOC.sub(r"\3", command)
    for pattern, reason in RULES:
        if re.search(pattern, command):
            return reason
    for match in CLUSTER_WRITE.finditer(command):
        if not re.search(r"--(?:kube-)?context[= ]kind-", match["args"]):
            return "cluster changes must name a local kind context"
    return None


def main() -> int:
    command = json.load(sys.stdin).get("tool_input", {}).get("command", "")
    if reason := blocked_reason(command):
        print(f"Blocked: {reason}.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
