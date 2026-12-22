"""Public contracts. The frontends need no knowledge of individual consoles."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from threading import Event
from typing import Protocol

Fingerprint = tuple[int, int, int, int, int]


class Skip(RuntimeError):
    """No eligible operation, e.g. unsupported input or destination already exists."""


class Failed(RuntimeError):
    """An engine or proof failed."""


class Cancelled(RuntimeError):
    """Cancellation requested before publication."""


class Retention(Enum):
    KEEP = auto()  # Never offer removal.
    LOSSLESS = auto()  # Explicit opt-in and exact proof required.
    MANUAL = auto()  # Only a separate, post-success Trash action.
    CONFIRM = auto()  # Also require a route-specific warning.


@dataclass(frozen=True)
class Detection:
    platform: str
    format: str
    metadata: object = None


@dataclass(frozen=True)
class Route:
    target: str
    retention: Retention
    warning: str = ""
    allow_scrub: bool = False


@dataclass(frozen=True)
class Options:
    delete: bool = False
    allow_scrub: bool = False


@dataclass(frozen=True)
class Proof:
    """An adapter returns this only after completing all checks on a staged file."""

    path: Path
    detail: str
    exact: bool = False


@dataclass(frozen=True)
class Context:
    source: Path
    info: Detection
    route: Route
    allow_scrub: bool
    cancel: Event
    log: Callable[[str], None]
    progress: Callable[[str, str], None]
    initial: Fingerprint

    def check(self) -> None:
        from .files import same_source
        from .process import check_cancel

        check_cancel(self.cancel)
        same_source(self.source, self.initial)

    def step(self, phase: str, detail: str = "") -> None:
        self.progress(phase, detail)
        self.check()


class Backend(Protocol):
    name: str
    extensions: tuple[str, ...]

    def detect(self, path: Path) -> Detection: ...
    def routes(self, info: Detection, cancel: Event) -> tuple[Route, ...]: ...
    def diagnostics(self, cancel: Event) -> list[str]: ...
    def plan(self, ctx: Context) -> tuple[str, int]:
        """Return the destination basename and temporary space budget, in bytes."""
        ...

    def convert(self, ctx: Context, stage: Path) -> Proof: ...


@dataclass(frozen=True)
class Selection:
    source: Path
    info: Detection | None = None
    routes: tuple[Route, ...] = ()
    reason: str = ""
    initial: Fingerprint | None = None
    backend: Backend | None = None
    notice: str = ""

    @property
    def targets(self) -> tuple[str, ...]:
        return tuple(route.target for route in self.routes)

    def route(self, target: str | None) -> Route | None:
        return next((r for r in self.routes if r.target == target), None)


@dataclass(frozen=True)
class Result:
    source: Path
    status: str
    detail: str
    output: Path | None = None
    size: int = 0
    trash: Route | None = None
    initial: Fingerprint | None = None
    published: Fingerprint | None = None
