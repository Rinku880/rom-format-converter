"""Stable import surface for adapters and frontends."""

from .files import fingerprint, same_source, trash_original
from .models import (
    Backend,
    Cancelled,
    Context,
    Detection,
    Failed,
    Fingerprint,
    Options,
    Proof,
    Result,
    Retention,
    Route,
    Selection,
    Skip,
)
from .process import check_cancel, run_capture
from .registry import Registry, common_targets

__all__ = [
    "Backend",
    "Cancelled",
    "Context",
    "Detection",
    "Failed",
    "Fingerprint",
    "Options",
    "Proof",
    "Registry",
    "Result",
    "Retention",
    "Route",
    "Selection",
    "Skip",
    "check_cancel",
    "common_targets",
    "fingerprint",
    "run_capture",
    "same_source",
    "trash_original",
]
