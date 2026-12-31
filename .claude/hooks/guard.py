"""Blocks shell commands that this project never allows an agent to run.

A guardrail against mistakes, not a sandbox: a determined caller can evade text matching.
"""

import json
import re
import sys

# Where a command can begin: a new line, a separator, or the text given to `sh -c`. Wrappers,
# variable assignments and an absolute path may come before its name.
START = (
    r"(?:^|[;&|(\n]|\b(?:ba|z|da)?sh\s+-\w*c\s+['\"])\s*"
    r"(?:(?:sudo|command|exec|time|nohup|xargs|env|\w+=\S*)\s+)*(?:/\S*/)?"
)
ARGS = r"[^;&|\n]*?\s"

RULES = [
    (
        START + rf"(?:tofu|terraform)\s(?:{ARGS})?(?:apply|destroy|import)\b",
        "this project never changes real infrastructure",
    ),
    (START + r"aws\s", "this project never calls a real AWS account"),
    (START + r"flux\s+bootstrap\b", "this project never bootstraps a real cluster"),
    (
        START + rf"git\s(?:{ARGS})?push\s(?:{ARGS})?(?:--force|--delete|--mirror|-\w*[fd]\b|\+\S|:\S)",
        "history on the remote is never rewritten",
    ),
    (
        START + rf"git\s(?:{ARGS})?(?:(?:commit|push)\s(?:{ARGS})?--no-verify\b|commit\s(?:[^;&|\n'\"]*?\s)?-[aqsv]*n)",
        "Git hooks are never skipped",
    ),
    (START + r"git\s[^;&|\n]*core\.hooksPath", "Git hooks are never skipped"),
    (START + r"gh\s+pr\s+merge\s[^;&|\n]*--admin\b", "branch protection is never bypassed"),
    (
        r"(?:^|[\s\"'=<@/])(?:secrets/[\w.-]+|\.env(?!\.example)(?:\.\w+)?)(?=$|[\s\"';&|)])",
        "secret files belong to the owner",
    ),
]
CLUSTER_VERBS = "apply|create|delete|patch|replace|install|upgrade|uninstall|rollback"
CLUSTER_WRITE = re.compile(START + rf"(?:kubectl|helm)\s(?=[^;&|\n]*\b(?:{CLUSTER_VERBS})\b)(?P<args>[^;&|\n]*)")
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
