import base64
import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from topo_mapper.exporters import to_standalone_html  # noqa: E402
from topo_mapper.probes import Hop, PathResult, ProbeStore  # noqa: E402
from topo_mapper.web.app import create_app  # noqa: E402
from topo_mapper.web.security import (  # noqa: E402
    AuthConfig,
    FailureLimiter,
    credentials_match,
    ensure_safe_bind,
)

AUTH = AuthConfig("admin", "correct horse battery")
TOKEN = "scrape-token-0123456789abcdef"
TOKEN_AUTH = AuthConfig("admin", "correct horse battery", scrape_token=TOKEN)


def basic(user, password):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "p.db"
    hops = tuple(
        Hop(ttl=i + 1, host=h, avg=float(i + 1)) for i, h in enumerate(["192.168.1.1", "1.1.1.1"])
    )
    with ProbeStore(path) as store:
        store.record(PathResult("cloudflare", 1000.0, True, True, hops))
    return path


@pytest.fixture
def client(db):
    return TestClient(create_app(db_path=db, auth=AUTH))


GOOD = basic("admin", "correct horse battery")


def test_everything_but_healthz_needs_credentials(client):
    assert client.get("/healthz").json() == {"ok": True}
    for path in ["/", "/api/topology", "/api/paths", "/api/changes", "/metrics", "/simple",
                 "/static/cytoscape.min.js", "/api/graph/data", "/api/graph/fields", "/api/health"]:
        r = client.get(path)
        assert r.status_code == 401, path
        assert "Basic" in r.headers["www-authenticate"]
        assert client.get(path, headers=basic("admin", "wrong")).status_code == 401
        assert client.get(path, headers=GOOD).status_code == 200, path


def test_security_headers_and_no_docs(client):
    r = client.get("/api/paths", headers=GOOD)
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"
    csp = r.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "frame-ancestors 'none'" in csp
    assert "http" not in csp
    for path in ["/docs", "/redoc", "/openapi.json"]:
        assert client.get(path, headers=GOOD).status_code == 404


def test_lockout_after_repeated_failures(db):
    client = TestClient(create_app(db_path=db, auth=AUTH))
    for _ in range(5):
        assert client.get("/api/paths", headers=basic("admin", "nope")).status_code == 401
    r = client.get("/api/paths", headers=GOOD)
    assert r.status_code == 429 and r.headers["retry-after"] == "300"


def test_public_addresses_are_masked_by_default(client):
    body = client.get("/api/topology", headers=GOOD).text + client.get("/metrics", headers=GOOD).text
    assert "1.1.1.1" not in body and "pub-" in body and "192.168.1.1" in body


def test_masking_can_be_turned_off(db):
    open_client = TestClient(create_app(db_path=db, redact=False))
    assert "1.1.1.1" in open_client.get("/metrics").text


def test_viewer_has_no_third_party_requests(client):
    html = client.get("/", headers=GOOD).text
    assert "cdnjs" not in html and "https://" not in html.split("<script>")[0]
    js = client.get("/static/cytoscape.min.js", headers=GOOD)
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]


def test_no_data_yet_is_graceful(tmp_path):
    client = TestClient(create_app(db_path=tmp_path / "missing.db"))
    assert client.get("/api/topology").json()["elements"] == []
    assert client.get("/metrics").status_code == 503


def test_snapshot_mode_serves_discovery_metrics_and_probe_endpoints_404(tmp_path):
    snap = tmp_path / "t.json"
    snap.write_text(json.dumps({"version": 1, "generated_at": "2026-01-01T00:00:00+00:00",
                                "seeds": [], "stats": {}, "devices": [], "links": []}))
    client = TestClient(create_app(snap))
    assert client.get("/api/topology").status_code == 200
    metrics = client.get("/metrics")
    assert metrics.status_code == 200 and "topo_discovery_last_run_timestamp_seconds 1767225600" in metrics.text
    assert client.get("/api/graph/data").json() == {"nodes": [], "edges": []}
    assert client.get("/api/paths").status_code == 404


def test_snapshot_mode_without_snapshot_is_503(tmp_path):
    client = TestClient(create_app(tmp_path / "missing.json"))
    assert client.get("/metrics").status_code == 503
    assert client.get("/api/graph/data").status_code == 503


def test_scrape_token_opens_machine_endpoints_only(db):
    client = TestClient(create_app(db_path=db, auth=TOKEN_AUTH))
    bearer = {"Authorization": f"Bearer {TOKEN}"}
    for path in ["/metrics", "/api/graph/data", "/api/graph/fields", "/api/health"]:
        assert client.get(path, headers=bearer).status_code == 200, path
        assert client.get(path, headers={"Authorization": "Bearer wrong-token-0123456789abc"}).status_code == 401
    for path in ["/", "/api/topology", "/api/paths", "/api/snapshot", "/simple"]:
        assert client.get(path, headers=bearer).status_code == 401, path
        client.get("/metrics", headers=bearer)  # a success resets the lockout counter
    assert client.get("/metrics", headers=GOOD).status_code == 200  # Basic auth still works


def test_without_token_configured_bearer_is_rejected(client):
    assert client.get("/metrics", headers={"Authorization": "Bearer "}).status_code == 401


def test_graph_endpoints_shape(client):
    fields = client.get("/api/graph/fields", headers=GOOD).json()
    data = client.get("/api/graph/data", headers=GOOD).json()
    node_fields = {f["field_name"] for f in fields["nodes_fields"]}
    edge_fields = {f["field_name"] for f in fields["edges_fields"]}
    assert data["nodes"] and data["edges"]
    assert all(set(n) == node_fields for n in data["nodes"])
    assert all(set(e) == edge_fields for e in data["edges"])
    assert "1.1.1.1" not in json.dumps(data)


def test_standalone_export_is_self_contained():
    html = to_standalone_html({"devices": [], "links": [], "stats": {}})
    assert "cdnjs" not in html and 'src="static/' not in html and "cytoscape" in html


def test_bind_safety_and_password_rules(monkeypatch):
    with pytest.raises(SystemExit):
        ensure_safe_bind("0.0.0.0", None)
    ensure_safe_bind("127.0.0.1", None)
    ensure_safe_bind("::1", None)
    ensure_safe_bind("0.0.0.0", AUTH)

    monkeypatch.setenv("TOPO_WEB_PASSWORD", "short")
    with pytest.raises(SystemExit):
        AuthConfig.from_env()
    monkeypatch.setenv("TOPO_WEB_PASSWORD", "long enough password")
    assert AuthConfig.from_env().user == "admin"
    assert AuthConfig.from_env().scrape_token is None
    monkeypatch.setenv("TOPO_SCRAPE_TOKEN", "too-short")
    with pytest.raises(SystemExit):
        AuthConfig.from_env()
    monkeypatch.setenv("TOPO_SCRAPE_TOKEN", TOKEN)
    assert AuthConfig.from_env().scrape_token == TOKEN
    monkeypatch.delenv("TOPO_WEB_PASSWORD")
    with pytest.raises(SystemExit):  # a token without a password would be silently useless
        AuthConfig.from_env()
    monkeypatch.delenv("TOPO_SCRAPE_TOKEN")
    assert AuthConfig.from_env() is None


def test_credentials_parser_rejects_garbage():
    for header in [None, "", "Bearer abc", "Basic !!!notbase64", "Basic " + base64.b64encode(b"\xff\xfe:x").decode()]:
        assert not credentials_match(header, AUTH)
    assert credentials_match(GOOD["Authorization"], AUTH)
    assert not credentials_match(basic("admin", "correct horse battery ")["Authorization"], AUTH)


def test_limiter_expires():
    now = [0.0]
    limiter = FailureLimiter(clock=lambda: now[0])
    for _ in range(5):
        limiter.failure("c")
    assert limiter.blocked("c")
    now[0] = 301
    assert not limiter.blocked("c")
