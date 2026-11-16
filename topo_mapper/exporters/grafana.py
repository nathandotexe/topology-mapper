"""Export to Grafana's Node Graph panel format.

The same ``{"nodes": [...], "edges": [...]}`` document works with two datasources:

* **Infinity** (``yesoreyeram-infinity-datasource``): two queries against
  ``/api/graph/data`` with root selectors ``nodes`` and ``edges``.
* **Node Graph API** (``hamedkarbasi93-nodegraphapi-datasource``): it calls
  ``/api/graph/fields``, ``/api/graph/data`` and ``/api/health``.

Field names follow the panel's defaults (``id``, ``title``, ``mainStat``, ...),
and ``detail__*`` fields show up in the panel's context menu.
See https://grafana.com/docs/grafana/latest/panels-visualizations/visualizations/node-graph/
"""
from __future__ import annotations

from ..probes.analysis import hop_status
from ..roles import ROLE_COLORS, UNREACHABLE_COLOR

STATUS_COLORS = {
    "up": "#56a64b",
    "degraded": "#f2cc0c",
    "down": "#e02f44",
    "unknown": "#8e8e8e",
}
EDGE_DEFAULT_COLOR = "#b0b7c3"

# (field name, type, display name). Every node / edge carries every field.
NODE_FIELDS = [
    ("id", "string", None),
    ("title", "string", None),
    ("subTitle", "string", None),
    ("mainStat", "string", None),
    ("secondaryStat", "string", None),
    ("color", "string", None),
    ("detail__status", "string", "Status"),
    ("detail__role", "string", "Role"),
    ("detail__address", "string", "Address"),
    ("detail__platform", "string", "Platform / scope"),
    ("detail__errors", "string", "Errors"),
]
EDGE_FIELDS = [
    ("id", "string", None),
    ("source", "string", None),
    ("target", "string", None),
    ("mainStat", "string", None),
    ("secondaryStat", "string", None),
    ("color", "string", None),
    ("detail__status", "string", "Status"),
    ("detail__interfaces", "string", "Interfaces"),
    ("detail__protocols", "string", "Seen by"),
]


def _field_spec(fields) -> list[dict]:
    spec = []
    for name, kind, display in fields:
        entry = {"field_name": name, "type": kind}
        if display:
            entry["displayName"] = display
        spec.append(entry)
    return spec


def grafana_fields() -> dict:
    """Body of ``/api/graph/fields`` for the Node Graph API datasource."""
    return {"nodes_fields": _field_spec(NODE_FIELDS), "edges_fields": _field_spec(EDGE_FIELDS)}


def _node_status(dev: dict, probe_mode: bool) -> str:
    if dev.get("reachable"):
        metrics = dev.get("metrics")
        return hop_status(metrics["loss_pct"]) if probe_mode and metrics else "up"
    if dev.get("errors"):
        return "down"
    return "unknown"


def _node(dev: dict, probe_mode: bool) -> dict:
    status = _node_status(dev, probe_mode)
    metrics = dev.get("metrics")
    role = dev.get("role") or "unknown"
    if probe_mode:
        color = STATUS_COLORS[status]
        main = f'{metrics["avg_ms"]} ms' if metrics else ""
        secondary = f'loss {metrics["loss_pct"]}%' if metrics else (dev.get("platform") or "")
    else:
        color = UNREACHABLE_COLOR if status == "down" else ROLE_COLORS.get(role, ROLE_COLORS["unknown"])
        main = role
        secondary = (dev.get("platform") or "")[:60]
    return {
        "id": dev["name"],
        "title": dev.get("label") or dev["name"],
        "subTitle": dev.get("mgmt_ip") or "",
        "mainStat": main,
        "secondaryStat": secondary,
        "color": color,
        "detail__status": status,
        "detail__role": role,
        "detail__address": dev.get("mgmt_ip") or "",
        "detail__platform": dev.get("platform") or "",
        "detail__errors": "; ".join(dev.get("errors") or []),
    }


def _edge(idx: int, link: dict, probe_mode: bool) -> dict:
    status = link.get("status") or "unknown"
    interfaces = f'{link["a_interface"]} ↔ {link["b_interface"]}'
    protocols = "/".join(link.get("protocols", []))
    if status in ("down", "degraded"):
        color = STATUS_COLORS[status]
    else:
        color = EDGE_DEFAULT_COLOR
    return {
        "id": f"e{idx}",
        "source": link["a_device"],
        "target": link["b_device"],
        "mainStat": status if probe_mode else interfaces,
        "secondaryStat": "" if probe_mode else protocols,
        "color": color,
        "detail__status": status,
        "detail__interfaces": interfaces,
        "detail__protocols": protocols,
    }


def to_grafana_nodegraph(snapshot: dict) -> dict:
    probe_mode = snapshot.get("mode") == "probe"
    return {
        "nodes": [_node(dev, probe_mode) for dev in snapshot.get("devices", [])],
        "edges": [_edge(i, link, probe_mode) for i, link in enumerate(snapshot.get("links", []))],
    }
