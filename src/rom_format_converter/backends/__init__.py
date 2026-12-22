"""Only this factory needs to know which adapters are installed."""

from ..core import Registry


def default_registry() -> Registry:
    return Registry([])
