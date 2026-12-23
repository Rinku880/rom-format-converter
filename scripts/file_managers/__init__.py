"""Ordered file manager integrations supported by the Linux installer."""

from . import cosmic, dolphin, nautilus, nemo, thunar

ADAPTERS = (
    dolphin.ADAPTER,
    nautilus.ADAPTER,
    nemo.ADAPTER,
    thunar.ADAPTER,
    cosmic.ADAPTER,
)
