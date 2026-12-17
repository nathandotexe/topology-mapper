"""Prometheus text exposition for probe results.

Hop addresses appear only as the ``host`` label of ``topo_hop_info`` so that
the other series keep stable labels when a route changes. With redaction on
(the default) public addresses are masked there as well.
"""
from __future__ import annotations

from ..promtext import CONTENT_TYPE, Exposition, build_info
from .analysis import effective_losses
from .graphview import describe_scope
from .redact import Redactor
from .store import ProbeStore

__all__ = ["CONTENT_TYPE", "render_metrics"]

_FAMILIES = [
    ("topo_probe_up", "gauge", "1 if the latest probe reached the target, else 0."),
    ("topo_probe_run_ok", "gauge", "1 if the latest probe ran and produced a usable report."),
    ("topo_probe_last_run_timestamp_seconds", "gauge", "Unix time of the latest probe run."),
    ("topo_probe_interval_seconds", "gauge", "Configured seconds between probes of the target."),
    ("topo_probe_duration_seconds", "gauge", "How long the latest probe run took."),
    ("topo_probe_hops", "gauge", "Number of hops that answered in the latest probe."),
    ("topo_target_rtt_seconds", "gauge", "Average round-trip time to the target."),
    ("topo_target_rtt_worst_seconds", "gauge", "Worst round-trip time to the target in the latest probe."),
    ("topo_target_rtt_stdev_seconds", "gauge", "Round-trip time standard deviation (jitter) to the target."),
    ("topo_target_loss_ratio", "gauge", "Packet loss to the target, 0 to 1."),
    ("topo_path_changes_total", "counter", "Route changes detected for the target."),
    ("topo_hop_rtt_seconds", "gauge", "Average round-trip time to a hop."),
    ("topo_hop_rtt_worst_seconds", "gauge", "Worst round-trip time to a hop in the latest probe."),
    ("topo_hop_rtt_stdev_seconds", "gauge", "Round-trip time standard deviation (jitter) to a hop."),
    ("topo_hop_loss_ratio", "gauge", "Effective loss at a hop, 0 to 1 (rate-limited middle hops ignored)."),
    ("topo_hop_responding", "gauge", "1 if the hop answered at all."),
    ("topo_hop_info", "gauge", "Address of the hop at this position in the latest path."),
]


def render_metrics(store: ProbeStore, redactor: Redactor) -> str:
    expo = Exposition()
    build_info(expo, "probe")
    for family in _FAMILIES:
        expo.declare(*family)
    counts = store.change_counts()

    for run in store.latest_runs():
        t = run.target
        expo.add("topo_probe_up", int(run.reached), target=t)
        expo.add("topo_probe_run_ok", int(run.ok), target=t)
        expo.add("topo_probe_last_run_timestamp_seconds", run.ts, target=t)
        if run.interval is not None:
            expo.add("topo_probe_interval_seconds", run.interval, target=t)
        if run.duration is not None:
            expo.add("topo_probe_duration_seconds", round(run.duration, 3), target=t)
        expo.add("topo_probe_hops", sum(1 for h in run.hops if h.host), target=t)
        expo.add("topo_path_changes_total", counts.get(t, 0), target=t)

        if run.ok and run.reached and run.hops:
            final = run.hops[-1]
            expo.add("topo_target_rtt_seconds", final.avg / 1000, target=t)
            expo.add("topo_target_rtt_worst_seconds", final.worst / 1000, target=t)
            expo.add("topo_target_rtt_stdev_seconds", final.stdev / 1000, target=t)
            expo.add("topo_target_loss_ratio", final.loss / 100, target=t)

        losses = effective_losses(run.hops)
        for hop in run.hops:
            responding = hop.host is not None
            expo.add("topo_hop_responding", int(responding), target=t, hop=hop.ttl)
            if not responding:
                continue
            expo.add("topo_hop_rtt_seconds", hop.avg / 1000, target=t, hop=hop.ttl)
            expo.add("topo_hop_rtt_worst_seconds", hop.worst / 1000, target=t, hop=hop.ttl)
            expo.add("topo_hop_rtt_stdev_seconds", hop.stdev / 1000, target=t, hop=hop.ttl)
            expo.add("topo_hop_loss_ratio", (losses[hop.ttl] or 0.0) / 100, target=t, hop=hop.ttl)
            expo.add("topo_hop_info", 1, target=t, hop=hop.ttl, host=redactor.ip(hop.host),
                     scope=describe_scope(hop.host) or "unknown")

    return expo.render()
