"""Prometheus metrics for a CDP/LLDP discovery snapshot.

Served at ``/metrics`` by ``topo-mapper serve --in topology.json``, or written
with ``export --format prometheus`` for node_exporter's textfile collector.
"""
from __future__ import annotations

from datetime import datetime

from ..promtext import Exposition, build_info

_FAMILIES = [
    ("topo_discovery_last_run_timestamp_seconds", "gauge", "Unix time the snapshot was generated."),
    ("topo_discovery_duration_seconds", "gauge", "How long the discovery walk took."),
    ("topo_discovery_devices", "gauge", "Devices in the snapshot by scan state."),
    ("topo_discovery_links", "gauge", "Links in the snapshot."),
    ("topo_device_up", "gauge", "1 if discovery logged in to the device, 0 if it tried and failed."),
    ("topo_device_info", "gauge", "Device role and management address, always 1."),
    ("topo_link_up", "gauge", "1 if the link is up, 0 if down. Links with unknown state are omitted."),
]


def _timestamp(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return None


def to_prometheus(snapshot: dict) -> str:
    expo = Exposition()
    build_info(expo, "discovery")
    for family in _FAMILIES:
        expo.declare(*family)

    ts = _timestamp(snapshot.get("generated_at"))
    if ts is not None:
        expo.add("topo_discovery_last_run_timestamp_seconds", ts)
    if snapshot.get("duration_seconds") is not None:
        expo.add("topo_discovery_duration_seconds", snapshot["duration_seconds"])

    devices = snapshot.get("devices", [])
    states = {"reachable": 0, "failed": 0, "not_scanned": 0}
    for dev in devices:
        failed = bool(dev.get("errors")) and not dev.get("reachable")
        state = "reachable" if dev.get("reachable") else "failed" if failed else "not_scanned"
        states[state] += 1
        if state != "not_scanned":
            expo.add("topo_device_up", int(state == "reachable"), device=dev["name"])
        expo.add("topo_device_info", 1, device=dev["name"], label=dev.get("label") or dev["name"],
                 role=dev.get("role") or "unknown", mgmt_ip=dev.get("mgmt_ip") or "")
    for state, count in states.items():
        expo.add("topo_discovery_devices", count, state=state)

    links = snapshot.get("links", [])
    expo.add("topo_discovery_links", len(links))
    for link in links:
        if link.get("status") in ("up", "down"):
            expo.add("topo_link_up", int(link["status"] == "up"),
                     a_device=link["a_device"], a_interface=link["a_interface"],
                     b_device=link["b_device"], b_interface=link["b_interface"])
    return expo.render()
