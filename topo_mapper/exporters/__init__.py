"""Snapshot exporters for downstream visualization tools."""
from __future__ import annotations

from .cytoscape import to_cytoscape, to_standalone_html
from .grafana import grafana_fields, to_grafana_nodegraph
from .prometheus import to_prometheus
from .simple import to_simple_html
from .text import to_mermaid

FORMATS = {
    "json": None,  # handled specially in the CLI (pretty passthrough)
    "cytoscape": to_cytoscape,
    "grafana": to_grafana_nodegraph,
    "prometheus": to_prometheus,
    "mermaid": to_mermaid,
    "html": to_standalone_html,
    "simple": to_simple_html,
}

__all__ = [
    "FORMATS",
    "grafana_fields",
    "to_cytoscape",
    "to_grafana_nodegraph",
    "to_mermaid",
    "to_prometheus",
    "to_simple_html",
    "to_standalone_html",
]
