"""TinyTuya local transport for the SmartSpin (protocol 3.4).

Reads everything; writes child lock (103), auto clean (4), clean (106),
clean delay (5), ambient light (16) and indicator light (109).

Data points (from the box's Tuya schema + live testing):
   4 auto_clean (bool)            5 delay_clean_time (min)     7 excretion_times_day
  21 notification bitmap: bit0 garbage_box_full, bit1..4 E1..E4
  22 fault bitmap: bit0..4 E1..E5 (E2 = lid removed, confirmed)
  24 status: standby/waiting/cleaning/cat_get_in/pause/garbage_box_full/Error
 101 motor_current   102 cat_duration_weight (raw: u16 seconds, u16 grams)
 103 child_lock     106 clean: standby/cleaning/pause
 107 history_record: enter/done/finish_clean/garbage_full/E1..E4

Some data points (e.g. 102) are only ever pushed, and some flags last only a
couple of seconds, so the integration keeps one persistent connection open and
listens for pushes instead of polling.
"""

from __future__ import annotations

import base64
import contextlib
import logging
import queue
import threading
import time
from collections.abc import Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import tinytuya

PROTOCOL_VERSION = 3.4
EXTRA_DPS = (4, 5, 10, 11, 12, 16, 105, 109, 111)

# Writable data points used by the integration's controls.
DP_AUTO_CLEAN = 4
DP_CLEAN_DELAY = 5
DP_AMBIENT_LIGHT = 16
DP_INDICATOR = 109
DP_CHILD_LOCK = 103
DP_CLEAN = 106
HEARTBEAT_SECONDS = 8
FULL_REFRESH_SECONDS = 60

_IN_STATUS_WORKER: ContextVar[bool] = ContextVar("smartspin_status_worker", default=False)


class _WorkerPrivacyFilter(logging.Filter):
    """Drop SDK records only in our worker; leave other SDK users untouched."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not _IN_STATUS_WORKER.get()


_PRIVACY_FILTER = _WorkerPrivacyFilter()


def _guard_sdk_loggers() -> None:
    for name in ("tinytuya", *tuple(logging.Logger.manager.loggerDict)):
        if name == "tinytuya" or name.startswith("tinytuya."):
            logging.getLogger(name).addFilter(_PRIVACY_FILTER)


def _bits(value: Any, names: tuple[str, ...]) -> list[str]:
    if type(value) is not int:
        return []
    return [name for i, name in enumerate(names) if value & (1 << i)]


NOTIFICATION_BITS = ("garbage_box_full", "E1", "E2", "E3", "E4")
FAULT_BITS = ("E1", "E2", "E3", "E4", "E5")


def decode_visit(raw: Any) -> tuple[int, float] | None:
    """DP 102: base64 of u16 duration (s) + u16 weight (g)."""
    if not isinstance(raw, str):
        return None
    try:
        data = base64.b64decode(raw, validate=True)
    except ValueError:
        return None
    if len(data) != 4:
        return None
    return int.from_bytes(data[:2], "big"), int.from_bytes(data[2:], "big") / 1000


@dataclass(frozen=True)
class Snapshot:
    """Validated values merged from status reads and pushes."""

    status: str
    fault: int
    clean_control_state: str
    history_record: str
    visits_today: int
    last_seen: datetime
    notification: int = 0
    raw_dps: dict = field(default_factory=dict)
    visit_duration: int | None = None
    cat_weight: float | None = None
    visit_time: datetime | None = None

    @property
    def drawer_full_live(self) -> bool:
        return bool(self.notification & 1) or self.status == "garbage_box_full"

    @property
    def error_codes(self) -> list[str]:
        codes = _bits(self.fault, FAULT_BITS) + _bits(self.notification, NOTIFICATION_BITS)[1:]
        if not codes and self.status == "Error":
            codes = ["unknown"]
        return sorted(set(codes))


class StatusReadError(Exception):
    """Sanitized local transport or response failure."""


def _is_error(response: Any) -> bool:
    return not isinstance(response, Mapping) or any(k in response for k in ("Error", "Err", "error"))


def snapshot_from_state(state: Mapping[str, Any], previous: Snapshot | None = None) -> Snapshot:
    """Build a snapshot from the merged data-point state."""
    values = {str(k): v for k, v in state.items()}
    for key in ("24", "106", "107"):
        if not isinstance(values.get(key), str) or not values[key]:
            raise StatusReadError("Invalid state data point")
    for key in ("7", "21", "22"):
        if key in values and (type(values[key]) is not int or values[key] < 0):
            raise StatusReadError("Invalid numeric data point")
    visits = values.get("7", previous.visits_today if previous else 0)

    def as_int(key: str) -> int:
        return values.get(key, 0)

    duration = weight = visit_time = None
    if previous:
        duration, weight, visit_time = previous.visit_duration, previous.cat_weight, previous.visit_time
    decoded = decode_visit(values.get("102"))
    if decoded and (previous is None or previous.raw_dps.get("102") != values.get("102")):
        duration, weight = decoded
        visit_time = datetime.now(UTC)
    return Snapshot(
        status=values["24"],
        fault=as_int("22"),
        notification=as_int("21"),
        clean_control_state=values["106"],
        history_record=values["107"],
        visits_today=visits,
        last_seen=datetime.now(UTC),
        raw_dps=values,
        visit_duration=duration,
        cat_weight=weight,
        visit_time=visit_time,
    )


def parse_status(response: Any) -> Snapshot:
    """One complete status response (used by setup validation)."""
    if _is_error(response) or not isinstance(response.get("dps"), Mapping):
        raise StatusReadError("Invalid status response")
    return snapshot_from_state(response["dps"])


class StatusDevice(tinytuya.Device):
    """Allow exactly one initial socket attempt with zero request retries.

    TinyTuya 1.20.0 shares socketRetryLimit between its initial connect loop
    (requires >=1) and request retry loop (must be 0). Restore it before the
    request loop processes any error. Do not override protocol commands.
    """

    def _get_socket(self, renew: bool) -> Any:
        retry_limit = self.socketRetryLimit
        self.socketRetryLimit = 1
        try:
            return super()._get_socket(renew)
        finally:
            self.socketRetryLimit = retry_limit


def _listener_device(device_id: str, host: str, local_key: str) -> tinytuya.Device:
    """Persistent connection for the live listener (reconnects are handled above it)."""
    device = tinytuya.Device(
        device_id, address=host, local_key=local_key, version=PROTOCOL_VERSION,
        connection_timeout=5, persist=True,
    )
    device.set_socketRetryLimit(1)
    return device


def poll_status(device_id: str, host: str, local_key: str) -> Snapshot:
    """Connect, read status once, close even on error; never leak SDK text."""
    _guard_sdk_loggers()
    token = _IN_STATUS_WORKER.set(True)
    device = None
    try:
        device = StatusDevice(
            device_id,
            address=host,
            local_key=local_key,
            version=PROTOCOL_VERSION,
            connection_timeout=5,
            connection_retry_limit=0,
            persist=False,
        )
        return parse_status(device.status())
    except Exception:
        raise StatusReadError("SmartSpin local status read failed") from None
    finally:
        try:
            if device is not None:
                device.close()
        except Exception:
            pass
        _IN_STATUS_WORKER.reset(token)


class LocalListener(threading.Thread):
    """Keep one persistent connection, merge pushes, reconnect with backoff."""

    def __init__(
        self,
        device_id: str,
        host: str,
        local_key: str,
        on_update: Callable[[Snapshot], None],
        on_lost: Callable[[], None],
        initial: Snapshot | None = None,
    ) -> None:
        super().__init__(name="smartspin-listener", daemon=True)
        self._args = (device_id, host, local_key)
        self._on_update = on_update
        self._on_lost = on_lost
        self._stop_event = threading.Event()
        self._state: dict[str, Any] = dict(initial.raw_dps) if initial else {}
        self._snapshot = initial
        self._device: tinytuya.Device | None = None
        self._commands: queue.SimpleQueue[tuple[int, Any]] = queue.SimpleQueue()
        self.connected = False

    def send(self, dp: int, value: Any) -> None:
        """Queue a data-point write; it goes out on the open connection within ~1s."""
        if not self.connected:
            raise StatusReadError("Not connected to the litter box")
        self._commands.put((dp, value))

    def stop(self) -> None:
        self._stop_event.set()
        try:
            if self._device is not None:
                self._device.close()
        except Exception:
            pass

    def _merge(self, dps: Mapping[str, Any], *, force: bool = False) -> None:
        changed = force
        for key, value in dps.items():
            key = str(key)
            if value is None:  # tinytuya placeholder for unknown DPs
                continue
            if self._state.get(key) != value:
                self._state[key] = value
                changed = True
        if not changed and self._snapshot is not None:
            return
        try:
            self._snapshot = snapshot_from_state(self._state, self._snapshot)
        except StatusReadError:
            return
        self._on_update(self._snapshot)

    def run(self) -> None:
        _guard_sdk_loggers()
        _IN_STATUS_WORKER.set(True)
        backoff = 5
        while not self._stop_event.is_set():
            try:
                self._session()
                backoff = 5
            except Exception:
                pass
            finally:
                self.connected = False
                try:
                    if self._device is not None:
                        self._device.close()
                except Exception:
                    pass
                self._device = None
                while not self._commands.empty():  # don't replay stale commands later
                    self._commands.get_nowait()
            if self._stop_event.is_set():
                break
            self._on_lost()
            self._stop_event.wait(backoff)
            backoff = min(backoff * 2, 60)

    def _session(self) -> None:
        device = self._device = _listener_device(*self._args)
        device.set_socketPersistent(True)
        first = device.status()
        if _is_error(first) or "dps" not in first:
            raise StatusReadError("status failed")
        # force: after a reconnect, tell HA we're available again even if unchanged.
        self._merge(first["dps"], force=True)
        device.set_socketTimeout(1)  # short listen slices so queued commands go out fast
        # Ask for settings the status read leaves out (auto clean, etc.).
        with contextlib.suppress(Exception):
            device.updatedps(list(EXTRA_DPS), nowait=True)
        self.connected = True
        last_beat = last_refresh = last_heard = time.monotonic()
        while not self._stop_event.is_set():
            while not self._commands.empty():
                dp, value = self._commands.get_nowait()
                device.set_value(dp, value, nowait=True)
            data = device.receive()
            now = time.monotonic()
            if isinstance(data, Mapping) and isinstance(data.get("dps"), Mapping):
                self._merge(data["dps"])
                last_heard = now
            elif isinstance(data, Mapping) and not _is_error(data):
                last_heard = now  # heartbeat reply
            if now - last_beat >= HEARTBEAT_SECONDS:
                device.heartbeat(nowait=True)
                last_beat = now
            if now - last_refresh >= FULL_REFRESH_SECONDS:
                fresh = device.status()
                if _is_error(fresh) or "dps" not in fresh:
                    raise StatusReadError("refresh failed")
                self._merge(fresh["dps"])
                last_refresh = last_heard = now
            if now - last_heard > 3 * HEARTBEAT_SECONDS + FULL_REFRESH_SECONDS:
                raise StatusReadError("connection went quiet")
