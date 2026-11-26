"""Live listener, derived sensors and controls (offline; real HA runtime)."""

from __future__ import annotations

import time
from types import MappingProxyType
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.exceptions import HomeAssistantError

from custom_components.petsafe_smartspin import api, async_setup_entry, async_unload_entry
from custom_components.petsafe_smartspin.const import DOMAIN

PREFIX = "custom_components.petsafe_smartspin"
LOCAL = {"host": "192.0.2.40", "device_id": "synthetic-device", "local_key": "0123456789abcdef"}
BASE = {"7": 1, "21": 0, "24": "standby", "103": True, "106": "standby", "107": "finish_clean"}


def test_decode_visit_real_samples():
    # Captured from a real box: 41 s / 5.565 kg and 32 s / 5.553 kg.
    assert api.decode_visit("ACkVvQ==") == (41, 5.565)
    assert api.decode_visit("ACAVsQ==") == (32, 5.553)
    assert api.decode_visit("not base64!") is None
    assert api.decode_visit("AAAA") is None  # wrong length
    assert api.decode_visit(None) is None


@pytest.mark.parametrize(
    ("dps", "full", "codes"),
    [
        (BASE, False, []),
        ({**BASE, "21": 1}, True, []),
        ({**BASE, "24": "garbage_box_full"}, True, []),
        ({**BASE, "21": 4, "22": 2, "24": "Error"}, False, ["E2"]),  # lid removed
        ({**BASE, "24": "Error"}, False, ["unknown"]),
    ],
)
def test_snapshot_flags(dps, full, codes):
    snap = api.snapshot_from_state(dps)
    assert snap.drawer_full_live is full
    assert snap.error_codes == codes


def test_snapshot_keeps_last_visit_until_new_one():
    first = api.snapshot_from_state({**BASE, "102": "ACkVvQ=="})
    same = api.snapshot_from_state({**BASE, "102": "ACkVvQ==", "7": 2}, first)
    assert (same.visit_duration, same.cat_weight, same.visit_time) == (
        41, 5.565, first.visit_time,
    )
    newer = api.snapshot_from_state({**BASE, "102": "ACAVsQ=="}, same)
    assert (newer.visit_duration, newer.cat_weight) == (32, 5.553)


class FakeBox:
    def __init__(self):
        self.dps = dict(BASE)
        self.sent, self.pending, self.closed = [], [], False

    def set_socketPersistent(self, value): pass
    def set_socketRetryLimit(self, value): pass
    def set_socketTimeout(self, value): pass
    def updatedps(self, dps, nowait=False): pass
    def heartbeat(self, nowait=True): pass

    def status(self):
        return {"dps": dict(self.dps)}

    def set_value(self, dp, value, nowait=False):
        self.sent.append((dp, value))
        self.pending.append({"dps": {str(dp): value}})

    def receive(self):
        if self.pending:
            return self.pending.pop(0)
        time.sleep(0.01)
        return None

    def close(self):
        self.closed = True


def test_listener_sends_commands_and_merges_pushes():
    box, updates = FakeBox(), []
    with patch.object(api, "_listener_device", return_value=box):
        listener = api.LocalListener("d", "h", "k", on_update=updates.append, on_lost=lambda: None)
        with pytest.raises(api.StatusReadError):
            listener.send(api.DP_CHILD_LOCK, False)  # not connected yet
        listener.start()
        for _ in range(200):
            if listener.connected:
                break
            time.sleep(0.01)
        listener.send(api.DP_CHILD_LOCK, False)
        listener.send(api.DP_CLEAN, "cleaning")
        for _ in range(200):
            if updates and updates[-1].raw_dps.get("106") == "cleaning":
                break
            time.sleep(0.01)
        listener.stop()
        listener.join(3)
    assert box.sent == [(103, False), (106, "cleaning")]
    assert updates[-1].raw_dps["103"] is False
    assert not listener.is_alive() and box.closed


@pytest.fixture
async def setup(hass, enable_custom_integrations, offline_listener):
    entry = ConfigEntry(
        domain=DOMAIN, version=1, minor_version=1, data=LOCAL.copy(), options={},
        unique_id=LOCAL["device_id"], title="SmartSpin", source="user",
        discovery_keys=MappingProxyType({}), subentries_data=[],
        state=ConfigEntryState.SETUP_IN_PROGRESS,
    )
    hass.config_entries._entries[entry.entry_id] = entry
    with patch(f"{PREFIX}.coordinator.poll_status", return_value=api.parse_status({"dps": BASE})):
        async with entry.setup_lock:
            assert await async_setup_entry(hass, entry)
        await hass.async_block_till_done()
    coordinator = entry.runtime_data

    async def push(**dps):
        state = {**coordinator.data.raw_dps, **dps}
        coordinator.async_set_updated_data(api.snapshot_from_state(state, coordinator.data))
        await hass.async_block_till_done()

    yield hass, coordinator, push, offline_listener.instances[-1]
    assert await async_unload_entry(hass, entry)
    await hass.async_block_till_done()


DRAWER = "binary_sensor.scoopfree_smartspin_drawer_full"


async def test_drawer_full_live_and_latched(setup):
    hass, _, push, _ = setup
    assert hass.states.get(DRAWER).state == "off"
    await push(**{"21": 1, "24": "garbage_box_full", "107": "garbage_full"})
    assert hass.states.get(DRAWER).state == "on"
    await push(**{"21": 0, "24": "standby"})  # box cleared its own flag: emptied
    assert hass.states.get(DRAWER).state == "off"
    await push(**{"107": "enter"})
    await push(**{"107": "garbage_full"})  # new full event without a live flag
    assert hass.states.get(DRAWER).state == "on"
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.scoopfree_smartspin_mark_drawer_emptied"},
        blocking=True,
    )
    assert hass.states.get(DRAWER).state == "off"
    await push(**{"7": 2})  # same history value again: stays cleared
    assert hass.states.get(DRAWER).state == "off"


async def test_live_binary_sensors(setup):
    hass, _, push, _ = setup
    await push(**{"24": "cat_get_in"})
    assert hass.states.get("binary_sensor.scoopfree_smartspin_cat_in_box").state == "on"
    await push(**{"24": "cleaning"})
    assert hass.states.get("binary_sensor.scoopfree_smartspin_cleaning").state == "on"
    await push(**{"21": 4, "22": 2, "24": "Error"})
    assert hass.states.get("binary_sensor.scoopfree_smartspin_lid_removed").state == "on"
    err = hass.states.get("binary_sensor.scoopfree_smartspin_error")
    assert err.state == "on" and err.attributes["codes"] == ["E2"]
    await push(**{"102": "ACkVvQ=="})
    assert hass.states.get("sensor.scoopfree_smartspin_cat_weight").state == "5.565"
    assert hass.states.get("sensor.scoopfree_smartspin_visit_duration").state == "41"


async def test_controls_send_data_points(setup):
    hass, _, _push, listener = setup
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.scoopfree_smartspin_child_lock"}, blocking=True
    )
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.scoopfree_smartspin_auto_clean"}, blocking=True
    )
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.scoopfree_smartspin_display"}, blocking=True
    )
    await hass.services.async_call(
        "number", "set_value",
        {"entity_id": "number.scoopfree_smartspin_clean_delay", "value": 20}, blocking=True,
    )
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.scoopfree_smartspin_clean_now"}, blocking=True
    )
    assert listener.sent == [(103, False), (4, True), (109, False), (5, 20), (106, "cleaning")]


@pytest.mark.parametrize(
    "dps",
    [{"24": "cat_get_in"}, {"24": "cleaning"}, {"21": 4, "22": 2, "24": "Error"},
     {"21": 1, "24": "garbage_box_full"}],
)
async def test_clean_now_refuses_unsafe_states(setup, dps):
    hass, _, push, listener = setup
    await push(**dps)
    with pytest.raises(HomeAssistantError, match="Not starting a clean"):
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.scoopfree_smartspin_clean_now"},
            blocking=True,
        )
    assert listener.sent == []
