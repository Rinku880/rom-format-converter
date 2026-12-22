"""Only this factory needs to know which adapters are installed."""

from ..core import Registry
from .dolphin_disc import DolphinBackend
from .switch import SwitchBackend


def default_registry() -> Registry:
    return Registry([DolphinBackend(), SwitchBackend()])
