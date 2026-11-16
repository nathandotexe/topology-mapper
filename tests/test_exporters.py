import json

import pytest

from topo_mapper.discovery import Discoverer
from topo_mapper.exporters import FORMATS, grafana_fields, to_grafana_nodegraph, to_prometheus
from topo_mapper.exporters.grafana import EDGE_FIELDS, NODE_FIELDS, STATUS_COLORS
from topo_mapper.graph import build_snapshot, load_snapshot, save_snapshot
from topo_mapper.probes import ProbeStore, Redactor
from topo_mapper.probes.graphview import build_path_snapshot
from topo_mapper.promtext import Exposition, number


@pytest.fixture
def demo_snapshot(demo_lab):
    result = Discoverer(demo_lab.factory(), enrich=True).run(demo_lab.seeds)
    return build_snapshot(result, demo_lab.seeds, duration_seconds=1.23456)


@pytest.fixture
def probe_snapshot(tmp_path):
    from tests.test_probes import result

    with ProbeStore(tmp_path / "p.db") as store:
        store.record(result("modem", ["192.168.1.1"]))
        store.record(result("cloudflare", ["192.168.1.1", None, "1.1.1.1"], loss={3: 40.0}))
        store.record(result("blackhole", ["192.168.1.1"], reached=False))
        return build_path_snapshot(store, Redactor("s"))


class TestPromText:
    @pytest.mark.parametrize("value,text", [
        (1, "1"), (0.0, "0"), (0.4, "0.4"), (1731700000.5, "1731700000.5"),
        (1731700000.0, "1731700000"), (0.0015, "0.0015"), (float("nan"), "NaN"),
        (float("inf"), "+Inf"),
    ])
    def test_number(self, value, text):
        assert number(value) == text

    def test_families_render_once_and_escape_labels(self):
        expo = Exposition()
        expo.declare("m", "gauge", "help")
        expo.declare("empty", "gauge", "never rendered")
        expo.add("m", 1, a='x"y\\z\n')
        expo.add("m", 2, a="b")
        text = expo.render()
        assert text.count("# TYPE m gauge") == 1 and "empty" not in text
        assert 'm{a="x\\"y\\\\z\\n"} 1' in text and text.endswith("\n")


class TestGrafana:
    def test_every_row_has_every_declared_field(self, demo_snapshot, probe_snapshot):
        node_names = [f[0] for f in NODE_FIELDS]
        edge_names = [f[0] for f in EDGE_FIELDS]
        for snap in (demo_snapshot, probe_snapshot):
            graph = to_grafana_nodegraph(snap)
            assert all(list(n) == node_names for n in graph["nodes"])
            assert all(list(e) == edge_names for e in graph["edges"])
            ids = {n["id"] for n in graph["nodes"]}
            assert all(e["source"] in ids and e["target"] in ids for e in graph["edges"])
            assert len({e["id"] for e in graph["edges"]}) == len(graph["edges"])

    def test_fields_endpoint_matches_rows(self):
        fields = grafana_fields()
        assert [f["field_name"] for f in fields["nodes_fields"]] == [f[0] for f in NODE_FIELDS]
        assert [f["field_name"] for f in fields["edges_fields"]] == [f[0] for f in EDGE_FIELDS]
        assert all(f["type"] in ("string", "number") for f in fields["nodes_fields"] + fields["edges_fields"])

    def test_discovery_mode_marks_failed_devices(self, demo_snapshot):
        nodes = {n["id"]: n for n in to_grafana_nodegraph(demo_snapshot)["nodes"]}
        failed = [n for n in nodes.values() if n["detail__status"] == "down"]
        assert failed and all(n["detail__errors"] for n in failed)
        assert nodes["core1"]["mainStat"] == "l3-switch"

    def test_probe_mode_colours_by_status_and_masks(self, probe_snapshot):
        graph = to_grafana_nodegraph(probe_snapshot)
        nodes = {n["id"]: n for n in graph["nodes"]}
        assert nodes["192.168.1.1"]["color"] == STATUS_COLORS["up"]
        assert nodes["192.168.1.1"]["mainStat"].endswith(" ms")
        assert nodes["unreached-blackhole"]["color"] == STATUS_COLORS["down"]
        assert nodes["silent-cloudflare-2"]["detail__status"] == "unknown"
        assert any(n["detail__status"] == "degraded" for n in graph["nodes"])
        assert "1.1.1.1" not in json.dumps(graph)


class TestDiscoveryMetrics:
    def test_metrics_from_demo_lab(self, demo_snapshot):
        text = to_prometheus(demo_snapshot)
        stats = demo_snapshot["stats"]
        assert f'topo_discovery_devices{{state="reachable"}} {stats["reachable"]}' in text
        assert f'topo_discovery_devices{{state="failed"}} {stats["failed"]}' in text
        assert f"topo_discovery_links {stats['links']}" in text
        assert 'topo_device_up{device="core1"} 1' in text
        failed = [d["name"] for d in demo_snapshot["devices"] if d["errors"] and not d["reachable"]]
        assert failed and all(f'topo_device_up{{device="{name}"}} 0' in text for name in failed)
        assert "topo_discovery_duration_seconds 1.235" in text
        assert 'mode="discovery"' in text and "e+" not in text

    def test_unknown_links_are_omitted(self):
        snap = {"generated_at": None, "devices": [], "links": [
            {"a_device": "a", "a_interface": "x", "b_device": "b", "b_interface": "y", "status": "unknown"},
            {"a_device": "a", "a_interface": "z", "b_device": "c", "b_interface": "y", "status": "down"},
        ]}
        text = to_prometheus(snap)
        assert text.count("topo_link_up{") == 1 and 'a_interface="z"' in text
        assert "topo_discovery_last_run_timestamp_seconds" not in text

    def test_export_format_registered(self):
        assert FORMATS["prometheus"] is to_prometheus


def test_save_snapshot_is_atomic(tmp_path, demo_snapshot):
    out = tmp_path / "topology.json"
    save_snapshot(out, demo_snapshot)
    save_snapshot(out, demo_snapshot)
    assert load_snapshot(out)["duration_seconds"] == 1.235
    assert [p.name for p in tmp_path.iterdir()] == ["topology.json"]
