"""Shared device identity so every platform registers the same named device."""

from __future__ import annotations

from homeassistant.helpers.entity import DeviceInfo

from .const import DOMAIN


def device_info(device_id: str) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, device_id)},
        name="ScoopFree SmartSpin",
        manufacturer="PetSafe",
        model="ScoopFree SmartSpin",
    )
