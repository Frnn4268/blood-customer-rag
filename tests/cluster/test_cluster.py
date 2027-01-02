"""Does the chart run under the restricted profile, and do its network rules hold?"""

import json
import secrets
import uuid

import httpx
import pytest
from conftest import CHART, FLUX, SPACE, Cluster, Signer, run
from containers import eventually

SHELL = "pgvector/pgvector:pg17@sha256:5b07d56d9dff59b4dcfa6bb385f1870c9c4a2f30389bab4444e8d361e0739061"
TELEMETRY = {"collector", "prometheus", "alertmanager", "tempo", "loki", "grafana"}


def test_every_pod_is_ready_and_nothing_restarted(cluster: Cluster):
    pods = json.loads(cluster.kubectl("get", "pods", "-n", SPACE, "-o", "json"))["items"]
    names = {pod["metadata"]["labels"]["app.kubernetes.io/name"] for pod in pods}
    assert names == {"gateway", "policy", "api", "agents", "documents", "egress", "graph", *TELEMETRY}
    for pod in pods:
        for state in pod["status"]["containerStatuses"]:
            assert state["ready"], pod["metadata"]["name"]
            assert state["restartCount"] == 0, pod["metadata"]["name"]


def test_permissions_hold_from_the_gateway_to_the_database(cluster: Cluster, signer: Signer):
    ana = signer.token("customer", "1")
    assert cluster.get("/v1/customers/1").status_code == 401
    assert cluster.get("/v1/customers/1", ana).json()["full_name"] == "Ana Uno"
    assert cluster.get("/v1/customers/2", ana).status_code == 404
    assert cluster.get("/v1/audit/events", ana).status_code == 403
    assert cluster.get("/v1/reports/usage", signer.token("admin")).json() == {"items": []}
    assert cluster.get("/docs/", ana).status_code == 403


def test_policies_are_loaded_into_the_knowledge_base(cluster: Cluster):
    assert int(cluster.sql("SELECT count(*) FROM kb.chunks")) > 10


def test_without_a_key_the_agents_wait(cluster: Cluster):
    assert "no Anthropic API key" in cluster.kubectl("logs", "-n", SPACE, "deployment/agents")
    assert cluster.sql("SELECT count(*) FROM chat.workers") == "0"


def test_one_request_is_in_the_metrics_the_logs_and_the_traces(cluster: Cluster, signer: Signer, grafana: httpx.Client):
    def read(source: str, path: str, **query: str) -> dict:
        found = grafana.get(f"/api/datasources/proxy/uid/{source}/{path}", params=query)
        return found.json() if found.status_code == 200 else {}

    def metric(query: str) -> list:
        return read("metrics", "api/v1/query", query=query).get("data", {}).get("result", [])

    def trace() -> str | None:
        # Asked again each time, because the program that reads the logs may have started later.
        assert cluster.get("/v1/customers/1", signer.token("customer", "1")).status_code == 200
        query = '{service_name="gateway"} | trace_id!=""'
        found = read("logs", "loki/api/v1/query_range", query=query, since="10m").get("data", {}).get("result", [])
        return found[0]["stream"]["trace_id"] if found else None

    known = eventually(trace, 90)
    eventually(lambda: read("traces", f"api/v2/traces/{known}").get("trace", {}).get("resourceSpans"), 60)
    eventually(lambda: metric('envoy_cluster_upstream_rq_completed_total{envoy_cluster_name="api"}'), 60)
    # Without a key the agents report nothing, and the alert about that needs their silence. Their output still arrives.
    waiting = '{service_name="agents"} |= "no Anthropic API key"'
    eventually(lambda: read("logs", "loki/api/v1/query_range", query=waiting, since="30m")["data"]["result"], 90)
    eventually(lambda: read("metrics", "api/v1/alertmanagers").get("data", {}).get("activeAlertmanagers"), 60)


def reach(cluster: Cluster, namespace: str, role: str, *targets: str) -> dict[str, bool]:
    """Starts a pod that calls itself `role`, and tells which addresses it can connect to."""
    # A new pod is open for about half a second, until its rules arrive. It is an accepted risk.
    # Then all at once, because each closed door takes four seconds.
    tries = "sleep 5; " + "".join(
        f"(timeout 4 bash -c '</dev/tcp/{t.replace(':', '/')}' 2>/dev/null && echo {t} yes || echo {t} no) & "
        for t in targets
    )
    name = f"probe-{uuid.uuid4().hex[:6]}"
    pod = {
        "apiVersion": "v1", "kind": "Pod",
        "metadata": {"name": name, "namespace": namespace, "labels": {
            "app.kubernetes.io/name": role, "app.kubernetes.io/instance": "rag"}},
        "spec": {
            "restartPolicy": "Never", "automountServiceAccountToken": False,
            "securityContext": {"runAsNonRoot": True, "runAsUser": 999, "seccompProfile": {"type": "RuntimeDefault"}},
            "containers": [{
                "name": "probe", "image": SHELL, "command": ["bash", "-c", tries + "wait"],
                "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}},
                # So that no Service sends real requests to it.
                "readinessProbe": {"exec": {"command": ["false"]}},
            }],
        },
    }  # fmt: skip
    cluster.apply(pod)
    cluster.kubectl(
        "wait", "-n", namespace, f"pod/{name}", "--for=jsonpath={.status.phase}=Succeeded", "--timeout=120s"
    )
    lines = cluster.kubectl("logs", "-n", namespace, name).split("\n")
    cluster.kubectl("delete", "pod", "-n", namespace, name, "--wait=false")
    return {line.split()[0]: line.endswith("yes") for line in lines if line}


API, POLICY, GRAPH, EGRESS = f"api.{SPACE}:8080", f"policy.{SPACE}:9191", f"graph.{SPACE}:6379", f"egress.{SPACE}:3128"
DATABASE, INTERNET, CONTROL = "db.outside:5432", "api.anthropic.com:443", "kubernetes.default:443"
COLLECTOR, METRICS, ALERTS = f"collector.{SPACE}:4318", f"prometheus.{SPACE}:9090", f"alertmanager.{SPACE}:9093"
LOGS, TRACES = f"loki.{SPACE}:3100", f"tempo.{SPACE}:3200"
EVERYTHING = (
    API, POLICY, GRAPH, EGRESS, DATABASE, INTERNET, CONTROL, COLLECTOR, METRICS, ALERTS, LOGS, TRACES,
)  # fmt: skip


@pytest.mark.parametrize(
    ("role", "allowed"),
    [
        ("stranger", set()),
        ("gateway", {API, POLICY, COLLECTOR}),
        ("policy", set()),
        ("api", {DATABASE}),
        ("agents", {DATABASE, GRAPH, EGRESS, COLLECTOR}),
        ("egress", {INTERNET}),
        ("graph", set()),
        ("ingest", {DATABASE, GRAPH}),
        ("documents", {DATABASE}),
        ("migrate", {DATABASE}),
        ("bootstrap", {DATABASE}),
        ("collector", {METRICS, LOGS}),
        ("prometheus", {ALERTS}),
        ("alertmanager", {INTERNET}),
        ("loki", set()),
        ("tempo", set()),
        ("grafana", {METRICS, LOGS, TRACES}),
    ],
)
def test_each_service_reaches_only_what_it_needs(cluster: Cluster, role: str, allowed: set[str]):
    assert {target for target, open_ in reach(cluster, SPACE, role, *EVERYTHING).items() if open_} == allowed


def test_the_probe_can_tell_an_open_door(cluster: Cluster):
    """Outside the namespace nothing limits a pod, so only the doors of our services stay closed."""
    found = reach(cluster, "outside", "agents", *EVERYTHING)
    assert {target for target, open_ in found.items() if open_} == {DATABASE, INTERNET, CONTROL}


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"image": "envoyproxy/envoy:distroless-v1.40.2"}, "Every image needs a digest"),
        ({"image": f"example.com/pgvector/pgvector@{SHELL.split('@')[1]}"}, "The chart does not use this image"),
        ({"securityContext": {"privileged": True}}, "violates PodSecurity"),
    ],
)
def test_unsafe_pods_are_refused(cluster: Cluster, change: dict, reason: str):
    container = {
        "name": "x", "image": SHELL, "command": ["true"],
        "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}},
    } | change  # fmt: skip
    pod = {
        "apiVersion": "v1", "kind": "Pod", "metadata": {"name": "unsafe", "namespace": SPACE},
        "spec": {
            "securityContext": {"runAsNonRoot": True, "runAsUser": 999, "seccompProfile": {"type": "RuntimeDefault"}},
            "containers": [container],
        },
    }  # fmt: skip
    with pytest.raises(AssertionError, match=reason):
        cluster.kubectl("apply", "--dry-run=server", "-f", "-", stdin=json.dumps(pod))
    container.update(
        image=SHELL, securityContext={"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}}
    )
    cluster.kubectl("apply", "--dry-run=server", "-f", "-", stdin=json.dumps(pod))


def test_an_upgrade_keeps_the_data_and_the_service(cluster: Cluster):
    cluster.helm("upgrade", "rag", CHART, "-n", SPACE, "-f", cluster.folder / "values.json",
                 "--set", "gateway.trustedProxies=1", "--wait", "--timeout", "8m")  # fmt: skip
    assert cluster.sql("SELECT count(*) FROM app.customers") == "6"
    assert "xff_num_trusted_hops" in cluster.kubectl("get", "configmap", "gateway", "-n", SPACE, "-o", "yaml")
    cluster.kubectl("rollout", "status", "-n", SPACE, "deployment/gateway", "--timeout=120s")


def test_every_password_changes_while_the_service_runs(cluster: Cluster, signer: Signer):
    holders = {
        "migrator": ("bootstrap", "migrate"), "api": ("bootstrap", "api"), "agents": ("bootstrap", "agents"),
        "ingest": ("bootstrap", "ingest"), "reports": ("bootstrap",),
    }  # fmt: skip
    new = {login: secrets.token_hex(16) for login in holders}
    for name in ("bootstrap", "migrate", "api", "agents", "ingest"):
        data = {f"db_{login}_password": new[login] for login, places in holders.items() if name in places}
        cluster.kubectl("patch", "secret", name, "-n", SPACE, "--type", "merge", "-p", json.dumps({"stringData": data}))
    old = cluster.sql("SELECT string_agg(rolpassword, ',' ORDER BY rolname) FROM pg_authid WHERE rolcanlogin")

    cluster.helm("upgrade", "rag", CHART, "-n", SPACE, "-f", cluster.folder / "values.json",
                 "--set", "passwordsVersion=2", "--wait", "--timeout", "8m")  # fmt: skip

    now = cluster.sql("SELECT string_agg(rolpassword, ',' ORDER BY rolname) FROM pg_authid WHERE rolcanlogin")
    same = set(old.split(",")) & set(now.split(","))
    assert len(same) == 2, "only the two administrators keep theirs"
    with cluster.tunnel("gateway", 443) as port:
        cluster.url = f"https://localhost:{port}"
        ana = signer.token("customer", "1")
        # It needs a new connection to the database, because the pods are new.
        eventually(lambda: cluster.get("/v1/customers/1", ana).status_code == 200, 60, (httpx.TransportError,))
    agents = cluster.kubectl("logs", "-n", SPACE, "deployment/agents", "--tail=20")
    assert "password" not in agents


def test_flux_files_match_the_definitions_of_their_controllers(cluster: Cluster):
    """Installs the definitions, and lets Kubernetes check every object without creating it."""
    controllers = flux("install", "--export", "--components=source-controller,kustomize-controller,helm-controller")
    cluster.kubectl("apply", "--server-side", "-f", "-", stdin=controllers)
    for repository, chart, version, option in (
        ("https://charts.external-secrets.io", "external-secrets", "2.15.0", "installCRDs=true"),
        ("https://kyverno.github.io/kyverno/", "kyverno", "3.10.0", "crds.install=true"),
    ):
        rendered = run("helm", "template", chart, chart, "--repo", repository, "--version", version, "--include-crds",
                       "--set", option)  # fmt: skip
        definitions = [part for part in rendered.split("\n---") if "\nkind: CustomResourceDefinition" in part]
        assert definitions, chart
        cluster.kubectl("apply", "--server-side", "-f", "-", stdin="\n---".join(definitions))
    cluster.kubectl("wait", "crd", "--all", "--for=condition=Established", "--timeout=60s")

    # Objects cannot be checked before their namespace exists, and these are created by the same files.
    for name in ("external-secrets", "kyverno"):
        cluster.kubectl("create", "namespace", name)
    example = FLUX / "clusters" / "example" / "cluster.yaml"
    known = json.loads(cluster.kubectl("create", "--dry-run=client", "-o", "json", "-f", example))["data"]
    for part in ("platform", "app", "clusters/example"):
        built = flux("envsubst", "--strict", stdin=cluster.kubectl("kustomize", FLUX / part), **known)
        assert "${" not in built
        cluster.kubectl("apply", "--server-side", "--force-conflicts", "--dry-run=server", "-f", "-", stdin=built)


def flux(*command: str, stdin: str = "", **variables: str) -> str:
    names = [part for name in variables for part in ("-e", name)]
    image = "ghcr.io/fluxcd/flux-cli:v2.10.1@sha256:0253c5c82a8d98858f33dfe722afdfde83aa17dce05571f5846c26ea40d71b50"
    return run("docker", "run", "--rm", "-i", *names, image, *command, stdin=stdin, **variables)
