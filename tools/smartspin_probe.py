"""SmartSpin probe: learn everything the box exposes, cloud + live.

    python tools/smartspin_probe.py cloud   # data-point definitions from Tuya's cloud
    python tools/smartspin_probe.py live    # live log of every data-point change

Before `live`: close the Companion app on all phones AND disable the PetSafe
SmartSpin integration in HA (Settings > Devices & services > ... > Disable),
because the box only accepts one local connection.

While `live` runs, type a note and press Enter (e.g. "pulled drawer out") to
drop a marker into the log; Ctrl+C stops and prints a summary.
Output files (written to the current folder, secrets redacted; don't commit them):
    probe-cloud.json   probe-live.csv
"""
from __future__ import annotations

import asyncio
import contextlib
import csv
import dataclasses
import getpass
import json
import os
import queue
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path.cwd()  # output files go here
sys.path.insert(0, str(ROOT / "custom_components" / "petsafe_smartspin"))
try:
    import truststore  # python.org builds lack system CAs
    truststore.inject_into_ssl()
except ImportError:
    pass

SECRET_WORDS = ("key", "secret", "token", "sid", "ecode", "password", "passwd", "uuid", "mac")
REGIONS = {
    "us": "https://a1.tuyaus.com/api.json", "eu": "https://a1.tuyaeu.com/api.json",
    "cn": "https://a1.tuyacn.com/api.json", "in": "https://a1.tuyain.com/api.json",
    "sg": "https://a1-sg.iotbing.com/api.json",
}


def redact(value):
    if isinstance(value, dict):
        return {k: ("<redacted>" if any(w in k.lower() for w in SECRET_WORDS) else redact(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def ask(prompt, env, default="", secret=False):
    if os.environ.get(env):
        return os.environ[env]
    value = (getpass.getpass if secret else input)(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
    return value or default


# ---------------------------------------------------------------- cloud ----
async def cloud():
    import aiohttp
    from vendor.models import TuyaMobileAppProfile
    from vendor.password_client import TuyaPasswordClient, _walk

    profile_path = Path(ask("Profile JSON path", "SS_PROFILE", str(HERE.parent / "petsafe-app-profile.json")))
    data = json.loads(profile_path.expanduser().read_text())
    names = {f.name for f in dataclasses.fields(TuyaMobileAppProfile)}
    profile = TuyaMobileAppProfile(**{k: v for k, v in data.items() if k in names and k != "endpoints"})
    email = ask("Companion email", "SS_EMAIL")
    password = ask("Companion password (hidden)", "SS_PASSWORD", secret=True)
    country = ask("Country code", "SS_COUNTRY", "1")
    region = ask("Region us/eu/cn/in/sg", "SS_REGION", "us")
    dev_id = ask("Device ID (Virtual ID)", "SS_DEVICE_ID")

    results = {}
    async with aiohttp.ClientSession() as session:
        client = TuyaPasswordClient(profile, session, username=email, endpoint=REGIONS[region])
        await client.login_with_password(password, country)
        print("Signed in.")
        # Read-only lookups; each is best effort and recorded either way.
        attempts = [
            ("thing.m.device.get", "4.1", {"devId": dev_id}),
            ("thing.m.device.get", "1.0", {"devId": dev_id}),
            ("thing.m.device.dp.get", "1.0", {"devId": dev_id}),
            ("thing.m.device.ref.info.my.list", "1.0", {}),
            ("thing.m.device.ref.info.my.list", "2.0", {}),
            ("thing.m.product.ref.info.get", "1.0", {"devId": dev_id}),
            ("thing.m.device.function.list", "1.0", {"devId": dev_id}),
            ("thing.m.device.status.get", "1.0", {"devId": dev_id}),
        ]
        for action, ver, payload in attempts:
            label = f"{action} v{ver}"
            try:
                results[label] = redact(await client._mobile_call(action, ver, payload))
                print(f"  OK    {label}")
            except Exception as e:
                results[label] = {"error": str(e)}
                print(f"  fail  {label}: {str(e)[:90]}")

    out = HERE / "probe-cloud.json"
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False))
    print(f"\nSaved {out.name} (secrets redacted).")

    # Pull out any data-point schema: Tuya ships it as a JSON string or list.
    schema = {}
    for blob in _walk(results):
        for key in ("schema", "schemaInfo", "dpSchema"):
            raw = blob.get(key)
            if isinstance(raw, dict):
                raw = raw.get("schema", raw)
            if isinstance(raw, str):
                try:
                    raw = json.loads(raw)
                except ValueError:
                    continue
            if isinstance(raw, list):
                for dp in raw:
                    if isinstance(dp, dict) and "id" in dp:
                        schema[str(dp["id"])] = dp
    if schema:
        print("\nData-point definitions found:")
        for dp_id in sorted(schema, key=int):
            dp = schema[dp_id]
            prop = dp.get("property") or {}
            if isinstance(prop, str):
                try:
                    prop = json.loads(prop)
                except ValueError:
                    prop = {}
            extra = prop.get("range") or prop.get("label") or ""
            print(f"  DP {dp_id:>4}  {dp.get('code', '?'):28} {dp.get('mode', ''):3} "
                  f"{prop.get('type', dp.get('type', '')):7} {extra}")
    else:
        print("\nNo schema found in the responses; inspect probe-cloud.json (secrets are redacted).")


# ----------------------------------------------------------------- live ----
def live():
    import tinytuya

    host = ask("Box IP", "SS_HOST")
    dev_id = ask("Device ID (Virtual ID)", "SS_DEVICE_ID")
    key = ask("Local key (hidden)", "SS_LOCAL_KEY", secret=True)

    d = tinytuya.Device(dev_id, host, key, version=3.4, persist=True)
    d.set_socketPersistent(True)
    d.set_socketRetryLimit(3)

    log_path = HERE / "probe-live.csv"
    new_file = not log_path.exists()
    log_file = open(log_path, "a", newline="")  # noqa: SIM115 - closed in the finally below
    writer = csv.writer(log_file)
    if new_file:
        writer.writerow(["time", "kind", "dp", "old", "new", "note"])

    state: dict[str, object] = {}
    seen: dict[str, list] = {}
    markers = queue.Queue()

    def stamp():
        return datetime.now().strftime("%H:%M:%S")

    def record(kind, dp="", old="", new="", note=""):
        writer.writerow([datetime.now().isoformat(timespec="seconds"), kind, dp, old, new, note])
        log_file.flush()

    def merge(dps: dict, source: str):
        for k, v in dps.items():
            k = str(k)
            old = state.get(k, "<new>")
            if old != v:
                state[k] = v
                seen.setdefault(k, [])
                if v not in seen[k]:
                    seen[k].append(v)
                print(f"{stamp()}  DP {k:>4}: {old!s:>14} -> {v!s:<14} ({source})")
                record("change", k, old, v, source)

    def read_input():
        for line in sys.stdin:
            markers.put(line.strip())

    threading.Thread(target=read_input, daemon=True).start()

    print("Connecting...")
    first = d.status()
    if not isinstance(first, dict) or "dps" not in first:
        sys.exit(f"Could not read status: {first}\n(Companion app closed? HA integration disabled?)")
    merge(first["dps"], "status")

    # Ask the box about every plausible DP id, so hidden ones show up.
    print("Probing for extra data points (may take ~20s)...")
    try:
        found = d.detect_available_dps()
        if isinstance(found, dict):
            merge(found, "detect")
    except Exception as e:
        print(f"  detect skipped: {e}")
    candidates = list(range(1, 30)) + list(range(100, 130))
    with contextlib.suppress(Exception):
        d.updatedps(candidates, nowait=True)

    print("\nListening. Type a note + Enter to mark what you just did. Ctrl+C to stop.\n")
    record("marker", note="start")
    last_beat = last_refresh = time.time()
    try:
        while True:
            while not markers.empty():
                note = markers.get()
                if note:
                    print(f"{stamp()}  ---- MARK: {note}")
                    record("marker", note=note)
            data = d.receive()
            if isinstance(data, dict):
                if "dps" in data:
                    merge(data["dps"], "push")
                elif data.get("Err") and data.get("Err") not in ("904",):
                    print(f"{stamp()}  (device said {data})")
            now = time.time()
            if now - last_beat > 8:
                d.heartbeat(nowait=True)
                last_beat = now
            if now - last_refresh > 30:  # full re-read catches anything not pushed
                fresh = d.status()
                if isinstance(fresh, dict) and "dps" in fresh:
                    merge(fresh["dps"], "poll")
                d.updatedps(candidates, nowait=True)
                last_refresh = now
    except KeyboardInterrupt:
        pass
    finally:
        record("marker", note="stop")
        log_file.close()
        d.close()

    print("\n\nSummary: every value seen per data point")
    for k in sorted(seen, key=lambda x: int(x) if x.isdigit() else 0):
        print(f"  DP {k:>4}: {seen[k]}")
    print(f"\nFull timeline saved to {log_path.name}. Paste the summary (and the CSV if useful).")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "cloud":
        asyncio.run(cloud())
    elif mode == "live":
        live()
    else:
        print(__doc__)
