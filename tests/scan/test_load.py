"""Does the API stay fast and correct at a steady 50 requests a second?"""

import json
import subprocess
import tempfile
from pathlib import Path

from environment import ROOT, Edge

K6 = "grafana/k6:2.4.0@sha256:d41bb79cd8de5a7ad619b53570e3712633e8bff0937010a5c6c57a4747e7a276"


def test_steady_load(edge: Edge, tokens: dict[str, str]):
    gateway = edge.compose("ps", "-q", "gateway").strip()
    before = int(edge.sql("SELECT count(*) FROM audit.events"))
    with tempfile.TemporaryDirectory(prefix="load-") as folder:
        Path(folder).chmod(0o755)
        (Path(folder) / "tokens.json").write_text(json.dumps(tokens))
        done = subprocess.run(
            ["docker", "run", "--rm", "--network", f"container:{gateway}", "--memory", "300m",
             "-v", f"{folder}:/run/load:ro", "-v", f"{edge.credentials}/gateway.crt:/gateway.crt:ro",
             "-v", f"{ROOT}/tests/scan/load.js:/load.js:ro", "-e", "SSL_CERT_FILE=/gateway.crt",
             K6, "run", "--quiet", "--no-usage-report", "/load.js"],
            capture_output=True, text=True, timeout=180,
        )  # fmt: skip
    print(done.stdout)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    assert "✗" not in done.stdout
    # Every read is in the audit log, also when many run at once.
    assert int(edge.sql("SELECT count(*) FROM audit.events")) - before >= 1400
