"""Ordered file manager integrations supported by the Linux installer."""

from . import dolphin, nautilus, nemo, thunar

ADAPTERS = (
    dolphin.ADAPTER,
    nautilus.ADAPTER,
    nemo.ADAPTER,
    thunar.ADAPTER,
)
