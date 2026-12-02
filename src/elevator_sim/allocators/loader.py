"""Isolated external .py allocator discovery and cross-platform timeout wrapper."""

from __future__ import annotations

import importlib.util
import inspect
import math
import queue
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

from elevator_sim.allocators.base import (
    AlgorithmExecutionError,
    AlgorithmLoadError,
    AlgorithmTimeoutError,
    AllocationDecision,
    Allocator,
    AllocatorProtocol,
    normalize_allocation_decision,
)
from elevator_sim.core import BuildingSnapshot, CallRequestSnapshot, SimulationConfig

__all__ = [
    "AlgorithmLoader",
    "FunctionAllocatorAdapter",
    "ProtectedAllocator",
]

_DEFAULT_TIMEOUT_MS = 50.0


def _accepts_positional_args(fn: Callable[..., Any], expected_count: int) -> bool:
    """Return True if fn can be called with exactly expected_count positional arguments."""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False

    required_pos = 0
    max_pos = 0
    has_var_pos = False
    for param in sig.parameters.values():
        if param.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        ):
            max_pos += 1
            if param.default is inspect.Parameter.empty:
                required_pos += 1
        elif param.kind is inspect.Parameter.VAR_POSITIONAL:
            has_var_pos = True
        elif param.kind is inspect.Parameter.KEYWORD_ONLY:
            if param.default is inspect.Parameter.empty:
                return False

    return required_pos <= expected_count and (has_var_pos or max_pos >= expected_count)


def _validate_positive_timeout(timeout_ms: float | None) -> float | None:
    if timeout_ms is None:
        return None
    if (
        isinstance(timeout_ms, bool)
        or not isinstance(timeout_ms, (int, float))
        or not math.isfinite(timeout_ms)
        or timeout_ms <= 0.0
    ):
        raise ValueError(f"timeout_ms must be finite and > 0, got {timeout_ms!r}")
    return float(timeout_ms)


class FunctionAllocatorAdapter(Allocator):
    """Adapts a standalone ``allocate(request, building)`` function to Allocator."""

    def __init__(
        self,
        allocate_fn: Callable[[CallRequestSnapshot, BuildingSnapshot], AllocationDecision | int],
        *,
        name: str,
        version: str = "1.0",
        on_start_fn: Callable[[SimulationConfig], Any] | None = None,
        on_tick_fn: Callable[[BuildingSnapshot], Any] | None = None,
    ) -> None:
        if not callable(allocate_fn) or not _accepts_positional_args(allocate_fn, 2):
            raise AlgorithmLoadError(
                "Standalone allocate function must accept (request, building) arguments"
            )
        if on_start_fn is not None and (
            not callable(on_start_fn) or not _accepts_positional_args(on_start_fn, 1)
        ):
            raise AlgorithmLoadError("Optional on_simulation_start hook must accept (config)")
        if on_tick_fn is not None and (
            not callable(on_tick_fn) or not _accepts_positional_args(on_tick_fn, 1)
        ):
            raise AlgorithmLoadError("Optional on_tick hook must accept (building)")

        self.name = name
        self.version = version
        self._allocate_fn = allocate_fn
        self._on_start_fn = on_start_fn
        self._on_tick_fn = on_tick_fn

    def on_simulation_start(self, config: SimulationConfig) -> None:
        if self._on_start_fn is not None:
            self._on_start_fn(config)

    def allocate(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> AllocationDecision | int:
        return self._allocate_fn(request, building)

    def on_tick(self, building: BuildingSnapshot) -> None:
        if self._on_tick_fn is not None:
            self._on_tick_fn(building)


class _DaemonCallRunner:
    """Runs plugin hooks on a dedicated daemon worker thread so timeouts never stall exit."""

    def __init__(self) -> None:
        self._tasks: queue.Queue[
            tuple[Callable[..., Any], tuple[Any, ...], queue.Queue[tuple[bool, Any]]]
        ] = queue.Queue()
        self._thread: threading.Thread | None = None

    def _ensure_worker(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            task_q = self._tasks

            def _loop() -> None:
                while True:
                    fn, args, reply_q = task_q.get()
                    try:
                        result = fn(*args)
                    except BaseException as exc:  # noqa: BLE001
                        reply_q.put((False, exc))
                    else:
                        reply_q.put((True, result))

            self._thread = threading.Thread(target=_loop, daemon=True)
            self._thread.start()

    def call(
        self,
        fn: Callable[..., Any],
        *args: Any,
        timeout_s: float,
    ) -> tuple[Any, float]:
        self._ensure_worker()
        reply_q: queue.Queue[tuple[bool, Any]] = queue.Queue(maxsize=1)
        self._tasks.put((fn, args, reply_q))
        t0 = time.perf_counter()
        try:
            ok, payload = reply_q.get(timeout=timeout_s)
        except queue.Empty as exc:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            # Detach the stalled worker thread; daemon=True guarantees clean process shutdown.
            self._tasks = queue.Queue()
            self._thread = None
            raise AlgorithmTimeoutError(
                f"Allocator call timed out after {elapsed_ms:.1f} ms "
                f"(limit {timeout_s * 1000.0:.1f} ms)"
            ) from exc

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if not ok:
            raise payload
        return payload, elapsed_ms


class ProtectedAllocator(Allocator):
    """Wraps any AllocatorProtocol with timeout protection, validation, and optional fallback."""

    def __init__(
        self,
        inner: AllocatorProtocol,
        *,
        timeout_ms: float | None = 50.0,
        fallback: AllocatorProtocol | None = None,
        abort_on_error: bool = True,
    ) -> None:
        validated_timeout = _validate_positive_timeout(timeout_ms)
        self.inner = inner
        raw_name = str(getattr(inner, "name", "") or "").strip()
        raw_version = str(getattr(inner, "version", "") or "").strip()
        self.name = raw_name or type(inner).__name__
        self.version = raw_version or "1.0"
        self._configured_timeout_ms = validated_timeout
        self._effective_timeout_ms = (
            validated_timeout if validated_timeout is not None else _DEFAULT_TIMEOUT_MS
        )
        self.fallback = fallback
        self.abort_on_error = abort_on_error
        self.faults: list[dict[str, Any]] = []
        self.max_observed_ms: float = 0.0
        self._last_config: SimulationConfig | None = None
        self._fallback_started: bool = False
        self._runner = _DaemonCallRunner()

    def _record_fault(
        self,
        *,
        hook: str,
        error: Exception,
        elapsed_ms: float,
        request_id: int | None = None,
    ) -> None:
        self.faults.append(
            {
                "hook": hook,
                "request_id": request_id,
                "error_type": type(error).__name__,
                "message": str(error),
                "elapsed_ms": round(elapsed_ms, 3),
            }
        )

    def _ensure_fallback_started(self) -> None:
        if (
            self.fallback is not None
            and not self._fallback_started
            and self._last_config is not None
        ):
            self.fallback.on_simulation_start(self._last_config)
            self._fallback_started = True

    def on_simulation_start(self, config: SimulationConfig) -> None:
        self._last_config = config
        self._fallback_started = False
        self.faults.clear()
        self.max_observed_ms = 0.0
        self._effective_timeout_ms = (
            self._configured_timeout_ms
            if self._configured_timeout_ms is not None
            else float(config.simulation.allocator_timeout_ms)
        )
        timeout_s = max(self._effective_timeout_ms / 1000.0, 0.001)
        try:
            _, elapsed_ms = self._runner.call(
                self.inner.on_simulation_start, config, timeout_s=timeout_s
            )
            self.max_observed_ms = max(self.max_observed_ms, elapsed_ms)
        except AlgorithmTimeoutError as exc:
            self._record_fault(
                hook="on_simulation_start",
                error=exc,
                elapsed_ms=self._effective_timeout_ms,
            )
            if self.abort_on_error or self.fallback is None:
                raise
            self._ensure_fallback_started()
        except Exception as exc:
            wrapped = AlgorithmExecutionError(
                f"Allocator {self.name!r} failed in on_simulation_start: {exc}"
            )
            self._record_fault(hook="on_simulation_start", error=wrapped, elapsed_ms=0.0)
            if self.abort_on_error or self.fallback is None:
                raise wrapped from exc
            self._ensure_fallback_started()

    def allocate(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> AllocationDecision:
        timeout_s = max(self._effective_timeout_ms / 1000.0, 0.001)
        try:
            raw_decision, elapsed_ms = self._runner.call(
                self.inner.allocate, request, building, timeout_s=timeout_s
            )
            self.max_observed_ms = max(self.max_observed_ms, elapsed_ms)
            return normalize_allocation_decision(
                raw_decision,
                elevator_count=len(building.elevators),
                allocator_name=self.name,
            )
        except AlgorithmTimeoutError as exc:
            self._record_fault(
                hook="allocate",
                request_id=request.id,
                error=exc,
                elapsed_ms=self._effective_timeout_ms,
            )
            if self.abort_on_error or self.fallback is None:
                raise
        except AlgorithmExecutionError as exc:
            self._record_fault(
                hook="allocate",
                request_id=request.id,
                error=exc,
                elapsed_ms=0.0,
            )
            if self.abort_on_error or self.fallback is None:
                raise
        except Exception as exc:
            wrapped = AlgorithmExecutionError(
                f"Allocator {self.name!r} raised in allocate(): {exc}"
            )
            self._record_fault(
                hook="allocate",
                request_id=request.id,
                error=wrapped,
                elapsed_ms=0.0,
            )
            if self.abort_on_error or self.fallback is None:
                raise wrapped from exc

        self._ensure_fallback_started()
        assert self.fallback is not None
        fallback_raw = self.fallback.allocate(request, building)
        return normalize_allocation_decision(
            fallback_raw,
            elevator_count=len(building.elevators),
            allocator_name=getattr(self.fallback, "name", type(self.fallback).__name__),
        )

    def on_tick(self, building: BuildingSnapshot) -> None:
        timeout_s = max(self._effective_timeout_ms / 1000.0, 0.001)
        try:
            _, elapsed_ms = self._runner.call(
                self.inner.on_tick, building, timeout_s=timeout_s
            )
            self.max_observed_ms = max(self.max_observed_ms, elapsed_ms)
        except AlgorithmTimeoutError as exc:
            self._record_fault(
                hook="on_tick", error=exc, elapsed_ms=self._effective_timeout_ms
            )
            if self.abort_on_error or self.fallback is None:
                raise
        except Exception as exc:
            wrapped = AlgorithmExecutionError(
                f"Allocator {self.name!r} failed in on_tick: {exc}"
            )
            self._record_fault(hook="on_tick", error=wrapped, elapsed_ms=0.0)
            if self.abort_on_error or self.fallback is None:
                raise wrapped from exc


class AlgorithmLoader:
    """Isolated dynamic loader for external classmate and benchmark ``.py`` allocators."""

    @classmethod
    def load_from_file(
        cls,
        path: str | Path,
        *,
        wrap_protected: bool = False,
        timeout_ms: float | None = None,
        fallback: AllocatorProtocol | None = None,
        abort_on_error: bool = True,
    ) -> Allocator:
        """Load an Allocator subclass or standalone allocate() function from a .py file."""
        if not wrap_protected and (
            timeout_ms is not None or fallback is not None or not abort_on_error
        ):
            raise ValueError(
                "Protection options (timeout_ms, fallback, abort_on_error=False) "
                "require wrap_protected=True"
            )
        source = Path(path)
        if not source.exists() or not source.is_file():
            raise AlgorithmLoadError(f"Plugin file not found: {source}")
        if source.suffix.lower() != ".py":
            raise AlgorithmLoadError(f"Plugin file must have .py extension, got {source.name!r}")

        mod_name = f"_elevator_plugin_{uuid4().hex}"
        spec = importlib.util.spec_from_file_location(mod_name, source)
        if spec is None or spec.loader is None:
            raise AlgorithmLoadError(f"Unable to build import spec for plugin {source}")

        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception as exc:
            raise AlgorithmLoadError(f"Failed importing plugin {source}: {exc}") from exc
        finally:
            sys.modules.pop(mod_name, None)

        instance = cls._discover_allocator(module, source, mod_name)
        if wrap_protected:
            return ProtectedAllocator(
                instance,
                timeout_ms=timeout_ms,
                fallback=fallback,
                abort_on_error=abort_on_error,
            )
        return instance

    @classmethod
    def _discover_allocator(
        cls,
        module: Any,
        source: Path,
        mod_name: str,
    ) -> Allocator:
        explicit_cls = getattr(module, "ALLOCATOR_CLASS", None)
        if explicit_cls is not None:
            return cls._instantiate_class(explicit_cls, source)

        candidates = [
            obj
            for obj in vars(module).values()
            if isinstance(obj, type)
            and obj.__module__ == mod_name
            and not inspect.isabstract(obj)
            and (issubclass(obj, Allocator) or callable(getattr(obj, "allocate", None)))
        ]
        if len(candidates) > 1:
            names = ", ".join(c.__name__ for c in candidates)
            raise AlgorithmLoadError(
                f"Multiple allocator classes found in {source} ({names}); "
                "set module attribute ALLOCATOR_CLASS to select one"
            )
        if len(candidates) == 1:
            return cls._instantiate_class(candidates[0], source)

        allocate_fn = getattr(module, "allocate", None)
        if allocate_fn is not None:
            plugin_name = str(
                getattr(module, "ALLOCATOR_NAME", getattr(module, "NAME", source.stem))
            )
            plugin_version = str(
                getattr(module, "ALLOCATOR_VERSION", getattr(module, "VERSION", "1.0"))
            )
            return FunctionAllocatorAdapter(
                allocate_fn,
                name=plugin_name,
                version=plugin_version,
                on_start_fn=getattr(module, "on_simulation_start", None),
                on_tick_fn=getattr(module, "on_tick", None),
            )

        raise AlgorithmLoadError(
            f"No concrete Allocator subclass or allocate(request, building) function found in "
            f"{source}"
        )

    @staticmethod
    def _instantiate_class(candidate_cls: Any, source: Path) -> Allocator:
        if not isinstance(candidate_cls, type) or inspect.isabstract(candidate_cls):
            raise AlgorithmLoadError(
                f"ALLOCATOR_CLASS in {source} must be a concrete class, got {candidate_cls!r}"
            )
        try:
            instance = candidate_cls()
        except Exception as exc:
            raise AlgorithmLoadError(
                f"Failed instantiating {candidate_cls.__name__} from {source}: {exc}"
            ) from exc

        if not isinstance(instance, AllocatorProtocol):
            raise AlgorithmLoadError(
                f"Class {candidate_cls.__name__} in {source} does not satisfy AllocatorProtocol"
            )
        if not isinstance(instance, Allocator):
            return FunctionAllocatorAdapter(
                instance.allocate,
                name=getattr(instance, "name", candidate_cls.__name__),
                version=getattr(instance, "version", "1.0"),
                on_start_fn=getattr(instance, "on_simulation_start", None),
                on_tick_fn=getattr(instance, "on_tick", None),
            )
        return instance
