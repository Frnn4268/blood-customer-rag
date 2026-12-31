"""OWASP ZAP attacks every operation of the API contract, through the gateway, as each kind of caller."""

import json
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

import pytest
from environment import ROOT, Edge

ZAP = "ghcr.io/zaproxy/zaproxy:2.17.1@sha256:fe2488fefce791fb4cb8588a19b0a3b055f50c66fb6fb729e0f91e3a2c9d88d8"
RISKS = {"0": "information", "1": "low", "2": "medium", "3": "high"}


@pytest.mark.parametrize("caller", ["support", "auditor"])
def test_zap_finds_nothing(edge: Edge, tokens: dict[str, str], caller: str):
    gateway = edge.compose("ps", "-q", "gateway").strip()
    earlier = len(_requests(edge))
    with tempfile.TemporaryDirectory(prefix="zap-") as folder:
        Path(folder).chmod(0o777)  # ZAP runs as another user and writes its report here.
        (Path(folder) / "openapi.yaml").write_text((ROOT / "api" / "openapi.yaml").read_text())
        (Path(folder) / "auth").write_text(f"ZAP_AUTH_HEADER_VALUE=Bearer {tokens[caller]}\n")
        done = subprocess.run(
            # Inside the network of the gateway, where its certificate is for `localhost`.
            ["docker", "run", "--rm", "--network", f"container:{gateway}", "--memory", "1500m",
             "--env-file", f"{folder}/auth", "-v", f"{folder}:/zap/wrk", ZAP,
             "zap-api-scan.py", "-t", "openapi.yaml", "-f", "openapi", "-O", "https://localhost:8443",
             "-J", "report.json", "-I"],
            capture_output=True, text=True, timeout=1200,
        )  # fmt: skip
        assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
        report = json.loads((Path(folder) / "report.json").read_text())
    alerts = [alert for site in report["site"] for alert in site["alerts"]]
    found = {
        f"{RISKS[a['riskcode']]}: {a['name']} ({a['instances'][0]['uri']})" for a in alerts if a["riskcode"] != "0"
    }
    assert found == set()
    # A scan that the gateway refused would find nothing either.
    sent = [json.loads(line) for line in _requests(edge)[earlier:]]
    reached = Counter(request["status"] for request in sent if request["reason"] == "via_upstream")
    print(f"{caller}: {len(sent)} requests, and the API answered {dict(reached)}")
    assert reached[200] > 0
    assert reached.total() > 150


def _requests(edge: Edge) -> list[str]:
    logs = edge.compose("logs", "--no-log-prefix", "gateway")
    return [line for line in logs.splitlines() if line.startswith("{")]
