"""Minimal Prometheus text exposition (format 0.0.4) without a client library."""
from __future__ import annotations

import math

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


def escape(value: object) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def number(value: float) -> str:
    """Full precision. ``.6g`` would turn a Unix timestamp into ``1.7317e+09``."""
    value = float(value)
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "+Inf" if value > 0 else "-Inf"
    if value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return repr(value)


class Exposition:
    """Collects samples per metric family and renders them grouped, HELP/TYPE once each."""

    def __init__(self) -> None:
        self._families: dict[str, tuple[str, str, list[str]]] = {}

    def declare(self, name: str, kind: str, help_text: str) -> None:
        self._families.setdefault(name, (kind, help_text, []))

    def add(self, name: str, value: float, **labels: object) -> None:
        label_text = ""
        if labels:
            label_text = "{" + ",".join(f'{k}="{escape(v)}"' for k, v in labels.items()) + "}"
        self._families[name][2].append(f"{name}{label_text} {number(value)}")

    def render(self) -> str:
        lines: list[str] = []
        for name, (kind, help_text, samples) in self._families.items():
            if samples:
                lines += [f"# HELP {name} {help_text}", f"# TYPE {name} {kind}", *samples]
        return "\n".join(lines) + "\n"


def build_info(expo: Exposition, mode: str) -> None:
    from . import __version__

    expo.declare("topo_build_info", "gauge", "Topo Mapper version and serving mode, always 1.")
    expo.add("topo_build_info", 1, version=__version__, mode=mode)
