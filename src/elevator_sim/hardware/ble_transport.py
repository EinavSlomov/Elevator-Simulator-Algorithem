"""BLE Nordic UART Service (NUS) transport with dedicated background event loop."""

from __future__ import annotations

import asyncio
import importlib
import queue
import threading
import time
from collections.abc import Callable, Coroutine
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import Any, Protocol, TypeVar

from elevator_sim.hardware.config import ESP32HardwareConfig
from elevator_sim.hardware.errors import (
    HardwareDependencyError,
    HardwareProtocolError,
    HardwareTimeoutError,
    HardwareTransportError,
)
from elevator_sim.hardware.transports import _decode_json_dict

NUS_SERVICE_UUID = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NUS_RX_CHAR_UUID = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
NUS_TX_CHAR_UUID = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"
_MAX_RX_FRAME_BYTES = 4096

_T = TypeVar("_T")

__all__ = [
    "BleClientLike",
    "BleUartTransport",
    "NUS_RX_CHAR_UUID",
    "NUS_SERVICE_UUID",
    "NUS_TX_CHAR_UUID",
]


class BleClientLike(Protocol):
    """Minimal async BLE GATT client surface needed for NUS transport & testing."""

    @property
    def is_connected(self) -> bool: ...

    async def connect(self) -> Any: ...

    async def disconnect(self) -> Any: ...

    async def start_notify(
        self,
        char_uuid: str,
        callback: Callable[[Any, bytearray], None],
    ) -> Any: ...

    async def write_gatt_char(
        self,
        char_uuid: str,
        data: bytes | bytearray,
        response: bool = False,
    ) -> Any: ...


class _BleLoopWorker:
    """Owns a dedicated asyncio event loop on a daemon thread."""

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="esp32-ble-loop",
            daemon=True,
        )
        self._thread.start()
        self._ready.wait(timeout=5.0)

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._ready.set()
        self._loop.run_forever()
        self._loop.close()

    def run(self, coro: Coroutine[Any, Any, _T], *, timeout_s: float) -> _T:
        if self._loop.is_closed():
            raise HardwareTransportError("BLE worker loop is closed")
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        try:
            return fut.result(timeout=timeout_s)
        except FuturesTimeoutError as exc:
            fut.cancel()
            raise HardwareTimeoutError(
                f"BLE operation timed out after {timeout_s:.3f}s"
            ) from exc

    def stop(self) -> None:
        if not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=2.0)


def _default_ble_client_factory(address: str | None, device_name: str) -> BleClientLike:
    try:
        bleak = importlib.import_module("bleak")
    except ImportError as exc:
        raise HardwareDependencyError(
            "BLE UART transport requires the optional 'bleak' package "
            "(install via `pip install -e .[hardware]`)"
        ) from exc

    if address:
        return bleak.BleakClient(address)

    class _NamedBleakClient:
        def __init__(self, target_name: str) -> None:
            self._target_name = target_name
            self._inner: Any = None

        @property
        def is_connected(self) -> bool:
            return bool(self._inner is not None and self._inner.is_connected)

        async def connect(self) -> None:
            dev = await bleak.BleakScanner.find_device_by_name(
                self._target_name,
                timeout=5.0,
            )
            if dev is None:
                raise HardwareTransportError(
                    f"BLE device {self._target_name!r} not found during scan"
                )
            self._inner = bleak.BleakClient(dev)
            await self._inner.connect()

        async def disconnect(self) -> None:
            if self._inner is not None:
                await self._inner.disconnect()

        async def start_notify(
            self,
            char_uuid: str,
            callback: Callable[[Any, bytearray], None],
        ) -> None:
            assert self._inner is not None
            await self._inner.start_notify(char_uuid, callback)

        async def write_gatt_char(
            self,
            char_uuid: str,
            data: bytes | bytearray,
            response: bool = False,
        ) -> None:
            assert self._inner is not None
            await self._inner.write_gatt_char(char_uuid, data, response=response)

    return _NamedBleakClient(device_name)


class BleUartTransport:
    """Thread-safe NDJSON-over-BLE NUS transport using a background asyncio thread."""

    transport_name: str = "ble_uart"

    def __init__(
        self,
        config: ESP32HardwareConfig,
        *,
        client_factory: Callable[[str | None, str], BleClientLike] | None = None,
    ) -> None:
        self._config = config
        self._client_factory = client_factory or _default_ble_client_factory
        self._worker: _BleLoopWorker | None = None
        self._client: BleClientLike | None = None
        self._io_lock = threading.Lock()
        self._rx_lock = threading.Lock()
        self._rx_buffer = bytearray()
        self._line_queue: queue.Queue[bytes] = queue.Queue()

    def _on_tx_notify(self, _sender: Any, data: bytearray) -> None:
        with self._rx_lock:
            self._rx_buffer.extend(data)
            if len(self._rx_buffer) > _MAX_RX_FRAME_BYTES and b"\n" not in self._rx_buffer:
                self._rx_buffer.clear()
                return
            while b"\n" in self._rx_buffer:
                line, rest = self._rx_buffer.split(b"\n", 1)
                self._rx_buffer = bytearray(rest)
                stripped = bytes(line).strip()
                if stripped:
                    self._line_queue.put_nowait(stripped)

    def _clear_stale_rx(self) -> None:
        with self._rx_lock:
            self._rx_buffer.clear()
        while True:
            try:
                self._line_queue.get_nowait()
            except queue.Empty:
                break

    def connect(self) -> None:
        """Connect BLE client and subscribe to TX notifications."""
        with self._io_lock:
            if self._client is not None and self._client.is_connected:
                return
            client = self._client_factory(
                self._config.ble_address,
                self._config.ble_device_name,
            )
            if self._worker is None:
                self._worker = _BleLoopWorker()

            async def _open() -> None:
                await client.connect()
                await client.start_notify(NUS_TX_CHAR_UUID, self._on_tx_notify)

            try:
                self._worker.run(_open(), timeout_s=max(10.0, self._config.timeout_ms / 1000.0))
            except HardwareDependencyError:
                raise
            except HardwareTimeoutError:
                raise
            except Exception as exc:
                raise HardwareTransportError(f"BLE connect failed: {exc}") from exc
            self._client = client

    def close(self) -> None:
        """Disconnect BLE link and stop the dedicated worker thread."""
        with self._io_lock:
            client = self._client
            worker = self._worker
            self._client = None
            self._worker = None
        if client is not None and worker is not None:
            try:
                if client.is_connected:
                    worker.run(client.disconnect(), timeout_s=2.0)
            except Exception:
                pass
        if worker is not None:
            worker.stop()

    def _exchange_ndjson(self, payload_bytes: bytes, timeout_s: float) -> bytes:
        with self._io_lock:
            if self._client is None or not self._client.is_connected:
                raise HardwareTransportError("BLE UART client is not connected")
            assert self._worker is not None
            self._clear_stale_rx()
            framed = payload_bytes if payload_bytes.endswith(b"\n") else payload_bytes + b"\n"
            chunk_size = int(self._config.ble_chunk_bytes)

            async def _send_chunks() -> None:
                assert self._client is not None
                for offset in range(0, len(framed), chunk_size):
                    await self._client.write_gatt_char(
                        NUS_RX_CHAR_UUID,
                        framed[offset : offset + chunk_size],
                        response=False,
                    )

            deadline = time.monotonic() + timeout_s
            remaining_write = max(0.001, deadline - time.monotonic())
            try:
                self._worker.run(_send_chunks(), timeout_s=remaining_write)
            except HardwareTimeoutError:
                raise
            except Exception as exc:
                raise HardwareTransportError(f"BLE GATT write failed: {exc}") from exc

            remaining_wait = deadline - time.monotonic()
            if remaining_wait <= 0.0:
                raise HardwareTimeoutError(
                    f"ESP32 BLE response timed out after {timeout_s:.3f}s"
                )
            try:
                line = self._line_queue.get(timeout=remaining_wait)
            except queue.Empty as exc:
                raise HardwareTimeoutError(
                    f"ESP32 BLE response timed out after {timeout_s:.3f}s"
                ) from exc
            if len(line) > _MAX_RX_FRAME_BYTES:
                raise HardwareProtocolError("BLE response exceeds maximum frame size")
            return line

    def health_check(self, timeout_s: float) -> dict[str, Any]:
        """Send an NDJSON ping over BLE NUS and parse status JSON."""
        if self._client is None or not self._client.is_connected:
            self.connect()
        raw = self._exchange_ndjson(b'{"cmd":"ping"}', timeout_s=timeout_s)
        return _decode_json_dict(raw)

    def request_allocation(self, payload_bytes: bytes, timeout_s: float) -> bytes:
        """Write compact allocation NDJSON over NUS and wait for response frame."""
        if self._client is None or not self._client.is_connected:
            self.connect()
        return self._exchange_ndjson(payload_bytes, timeout_s=timeout_s)
