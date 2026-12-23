"""Ordered file manager integrations supported by the Linux installer."""

from . import dolphin, nautilus

ADAPTERS = (
    dolphin.ADAPTER,
    nautilus.ADAPTER,
)
