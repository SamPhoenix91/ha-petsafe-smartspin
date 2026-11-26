"""Fetch a PetSafe SmartSpin's Tuya local key outside Home Assistant, step by step.

Uses the same vendored Tuya mobile client as the ha-petsafe-smartspin
integration, but reports exactly which step fails and Tuya's own error code,
follows the region the login tells it to use, and can test the key locally.

From the repository root, with Python 3.12+:
    python -m venv .venv && .venv/bin/pip install aiohttp cryptography tinytuya truststore
    .venv/bin/python tools/get_local_key.py ../petsafe-app-profile.json

It prompts for everything else. The password is never echoed or saved.
The local key is printed at the end: copy it into HA, don't paste it in chats.
"""
import asyncio
import dataclasses
import getpass
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "petsafe_smartspin"))
try:
    # python.org builds ship without system CAs; trust the macOS keychain instead.
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    print("Tip: '-m pip install truststore' if you see CERTIFICATE_VERIFY_FAILED.")
try:
    import aiohttp
    from vendor.models import TuyaMobileAppProfile
    from vendor.password_client import TuyaPasswordClient, _walk
except ImportError as e:
    sys.exit(f"Install the dependencies first: pip install aiohttp cryptography tinytuya truststore ({e}).")

REGIONS = {
    "us": "https://a1.tuyaus.com/api.json",
    "eu": "https://a1.tuyaeu.com/api.json",
    "cn": "https://a1.tuyacn.com/api.json",
    "in": "https://a1.tuyain.com/api.json",
    "sg": "https://a1-sg.iotbing.com/api.json",
}


def step(msg):
    print(f"\n==> {msg}")


def fail(msg, err=None):
    detail = f"\n    {type(err).__name__}: {err}" if err else ""
    if err is not None and err.__cause__ is not None:
        detail += f"\n    caused by {type(err.__cause__).__name__}: {err.__cause__}"
    sys.exit(f"FAILED: {msg}{detail}")


async def main():
    profile_path = Path(sys.argv[1] if len(sys.argv) > 1 else "../petsafe-app-profile.json")
    data = json.loads(profile_path.expanduser().read_text())
    known = {f.name for f in dataclasses.fields(TuyaMobileAppProfile)}
    profile = TuyaMobileAppProfile(**{k: v for k, v in data.items() if k in known and k != "endpoints"})
    print(f"Profile: {profile.name}")

    email = input("Companion email: ").strip()
    password = getpass.getpass("Companion password (hidden): ")
    country = input("Country code [1]: ").strip() or "1"
    region = input("Region us/eu/cn/in/sg [us]: ").strip() or "us"
    device_id = input("Device ID (Virtual ID), blank to just list devices: ").strip()

    async with aiohttp.ClientSession() as session:
        client = TuyaPasswordClient(profile, session, username=email, endpoint=REGIONS[region])

        step(f"Signing in via {region} region")
        try:
            await client.login_with_password(password, country)
        except Exception as e:
            fail("sign-in. Wrong password/region, an Apple/Google account, or the "
                 "profile was rejected (look for SIGN/APPKEY/CLIENT in the code below).", e)
        print(f"OK. Account API endpoint: {client.mobile_url}")

        step("Listing homes and devices (best effort)")
        found = {}
        try:
            homes = await client._mobile_call("thing.m.location.list", "2.1", {})
            for home in _walk(homes):
                gid = home.get("groupId") or home.get("gid")
                if not gid or "name" not in home:
                    continue
                print(f"  Home: {home['name']}")
                try:
                    devs = await client._mobile_call("thing.m.my.group.device.list", "1.0", {"gid": gid})
                    for d in _walk(devs):
                        if d.get("devId"):
                            found[d["devId"]] = d
                            print(f"    {d.get('name', '?'):30} devId={d['devId']}  "
                                  f"has localKey={'localKey' in d}")
                except Exception as e:
                    print(f"    (device list failed: {e})")
        except Exception as e:
            print(f"  (home list failed: {e}). Not fatal.")

        if not device_id:
            if len(found) == 1:
                device_id = next(iter(found))
                print(f"Using the only device found: {device_id}")
            else:
                if not found:
                    print("  (No devices came back from the list; enter the Virtual ID instead.)")
                device_id = input("Device ID (Virtual ID or a devId above): ").strip()
                if not device_id:
                    sys.exit("No device ID given.")

        step(f"Looking up device {device_id}")
        key = None
        d = found.get(device_id)
        if d and isinstance(d.get("localKey"), str):
            key = d["localKey"]
        else:
            try:
                resp = await client._mobile_call("thing.m.device.get", "4.1", {"devId": device_id})
            except Exception as e:
                fail("device lookup. If this says the device doesn't exist or no permission, "
                     "the Virtual ID is not the right ID, or the box is shared to you "
                     "rather than owned by this account.", e)
            for c in _walk(resp):
                if c.get("devId", device_id) == device_id and isinstance(c.get("localKey"), str):
                    key = c["localKey"]
                    break
            if not key:
                fail("the device response had no localKey. Keys present: "
                     + ", ".join(sorted({k for c in _walk(resp) for k in c})[:40]))
        print(f"OK. Got a {len(key)}-character local key.")

    step("Testing the key on your LAN (optional)")
    host = input("Box IP address (blank to skip): ").strip()
    if host:
        try:
            import tinytuya
        except ImportError:
            print("  tinytuya not installed; skipping.")
        else:
            for ver in (3.5, 3.4, 3.3):
                dev = tinytuya.Device(device_id, host, key, version=ver, connection_timeout=5)
                dev.set_socketRetryLimit(1)
                status = dev.status()
                ok = isinstance(status, dict) and "dps" in status
                print(f"  protocol {ver}: {'OK ' + str(status['dps']) if ok else status}")
                if ok:
                    break
            print("  If every version fails: close the Companion app on all phones "
                  "(boxes allow one local connection), and check HA/this Mac can reach that IP.")

    print("\n" + "=" * 60)
    print(f"Device ID: {device_id}\nLocal key: {key}")
    print("=" * 60)
    print("In HA choose 'Local credentials' and enter IP, device ID and this key.")
    print("Keep the key private; don't paste it into issues or chats.")


asyncio.run(main())
