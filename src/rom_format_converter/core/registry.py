"""Plan one local job at a time and enforce the publication and retention contract."""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable, Iterable
from pathlib import Path
from threading import Event

from . import files
from .models import (
    Backend,
    Cancelled,
    Context,
    Failed,
    Fingerprint,
    Options,
    Proof,
    Result,
    Retention,
    Selection,
    Skip,
)
from .process import check_cancel


def common_targets(rows: Iterable[Selection]) -> tuple[str, ...]:
    """A recognized file with no available engine blocks a common destination."""
    choices = [row.targets for row in rows if row.info is not None]
    if not choices:
        return ()
    return tuple(fmt for fmt in choices[0] if all(fmt in opts for opts in choices[1:]))


def _finish(
    ctx: Context, options: Options, proof: Proof, final: Path, staged: Fingerprint
) -> Result:
    """The output exists now. A sync or removal failure must never trigger a retry."""
    detail = proof.detail
    try:
        files.sync_directory(final.parent)
    except OSError as exc:
        # The verified file was published, but durability is uncertain.
        return Result(ctx.source, "Completed", f"{detail} (sync warning: {exc})", final, staged[2])

    def check_output() -> Fingerprint:
        try:
            stamp = files.fingerprint(final)
            # Publishing can change ctime but must preserve file identity and contents.
            if stamp[:4] != staged[:4] or final.stat().st_nlink != 1:
                raise Failed("Published output identity changed. Original preserved.")
            return stamp
        except (Skip, OSError) as exc:
            raise Failed("Published output unavailable. Original preserved.") from exc

    published = check_output()
    try:
        ctx.check()
        if ctx.route.retention in (Retention.MANUAL, Retention.CONFIRM):
            return Result(
                ctx.source, "Completed", detail, final, staged[2], ctx.route, ctx.initial, published
            )
        if options.delete and ctx.route.retention is Retention.LOSSLESS and proof.exact:
            if check_output() != published:
                raise Failed("Output changed after verification. Original preserved.")
            ctx.check()
            ctx.source.unlink()
            detail = f"{ctx.route.target.upper()} verified, {ctx.info.format.upper()} deleted"
            files.sync_directory(final.parent)
    except (OSError, Skip, Cancelled) as error:
        detail += f" (post-publication warning: {error})"
    return Result(ctx.source, "Completed", detail, final, staged[2])


def _execute(backend: Backend, ctx: Context, options: Options) -> Result:
    ctx.check()
    final = files.destination(ctx.source, *backend.plan(ctx))
    ctx.check()
    stage = Path(tempfile.mkdtemp(prefix=".rom-format-converter-", dir=final.parent))
    try:
        proof = backend.convert(ctx, stage)
        staged = files.sync_output(proof.path, stage)
        ctx.step("Publish", final.name)
        if files.fingerprint(proof.path) != staged:
            raise Failed("Output changed after verification")
        try:
            files.publish_no_overwrite(proof.path, final)
        except FileExistsError:
            raise Skip(f"Destination appeared during conversion: {final.name}") from None
        return _finish(ctx, options, proof, final, staged)
    finally:
        try:
            shutil.rmtree(stage)
        except OSError as exc:
            ctx.log(f"Could not clean up {stage}: {exc}")


class Registry:
    def __init__(self, backends: Iterable[Backend]):
        self.backends = tuple(backends)
        self._by_extension: dict[str, list[Backend]] = {}
        for backend in self.backends:
            for ext in backend.extensions:
                self._by_extension.setdefault(ext, []).append(backend)

    def inspect(self, path: Path, cancel: Event) -> Selection:
        """Extensions narrow the candidate set. Authority stays with header detectors."""
        source = path
        info = None
        try:
            check_cancel(cancel)
            source = path.parent.resolve(strict=True) / path.name
            initial = files.fingerprint(source)
            candidates = self._by_extension.get(source.suffix.lower().lstrip("."), ())
            matches = []
            reasons = []
            for backend in candidates:
                check_cancel(cancel)
                try:
                    matches.append((backend, backend.detect(source)))
                except Skip as exc:
                    reasons.append(str(exc))
            if not matches:
                raise Skip(" / ".join(reasons) or "Unsupported file extension")
            if len(matches) > 1:
                raise Skip("Multiple detectors matched this file")
            backend, info = matches[0]
            routes = backend.routes(info, cancel)
            if not routes:
                raise Skip("No conversion engines available for this file")
            files.same_source(source, initial)
            notice = getattr(backend, "notice", None)
            return Selection(
                source,
                info,
                routes,
                initial=initial,
                backend=backend,
                notice=notice(info) if notice else "",
            )
        except (OSError, ValueError, RuntimeError) as exc:
            return Selection(source, info, reason=str(exc))
        except Exception as exc:
            # One broken adapter must not abort detection of the rest of a batch.
            return Selection(source, info, reason=f"Detector failed ({type(exc).__name__})")

    def run(
        self,
        row: Selection,
        target: str | None,
        options: Options,
        cancel: Event,
        log: Callable[[str], None] = lambda _: None,
        progress: Callable[[str, str], None] = lambda *_: None,
    ) -> Result:
        """Run independently of Qt. Revalidate the preview before trusting its policy."""

        def step(phase: str, detail: str = "") -> None:
            log(f"{phase} · {detail}" if detail else phase)
            progress(phase, detail)

        source = row.source
        log(f"\n=== {source} ===")
        try:
            check_cancel(cancel)
            route = row.route(target)
            if not route or not row.info or not row.initial or not row.backend:
                raise Skip(
                    row.reason
                    or (
                        "Skipped by user" if not target else f"Unavailable target: {target.upper()}"
                    )
                )
            step("Detect/validate", source.name)
            files.same_source(source, row.initial)
            if row.backend not in self.backends or row.backend.detect(source) != row.info:
                raise Skip("Metadata changed since selection")
            if route not in row.backend.routes(row.info, cancel):
                raise Skip("Available conversion routes changed since selection")
            ctx = Context(
                source,
                row.info,
                route,
                options.allow_scrub and route.allow_scrub,
                cancel,
                log,
                step,
                row.initial,
            )
            result = _execute(row.backend, ctx, options)
        except Cancelled:
            result = Result(source, "Cancelled", "Original preserved")
        except Skip as exc:
            result = Result(source, "Skipped", str(exc))
        except (OSError, Failed, ValueError) as exc:
            result = Result(source, "Failed", str(exc))
        except Exception as exc:
            result = Result(source, "Failed", f"Unexpected adapter error ({type(exc).__name__})")
        log(f"{result.status}: {result.detail}")
        return result
