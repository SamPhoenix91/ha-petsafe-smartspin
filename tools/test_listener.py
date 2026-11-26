"""Run the integration's LocalListener against the real box (no HA needed).

    python tools/test_listener.py

Disable the HA integration and close the Companion app first.
Commands (type + Enter): lock on|off, auto on|off, light on|off, indicator on|off,
  delay <1-60>, clean, quit
"""
import getpass
import importlib.util
import sys
import time
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "api", Path(__file__).resolve().parents[1] / "custom_components/petsafe_smartspin/api.py")
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

host = input("Box IP: ").strip()
dev_id = input("Device ID (Virtual ID): ").strip()
key = getpass.getpass("Local key (hidden): ").strip()


def on_update(s):
    print(f"{time.strftime('%H:%M:%S')}  status={s.status:16} drawer_full_live={s.drawer_full_live!s:5} "
          f"errors={s.error_codes} lock={s.raw_dps.get('103')} auto={s.raw_dps.get('4')} "
          f"delay={s.raw_dps.get('5')} light={s.raw_dps.get('16')} indicator={s.raw_dps.get('109')} "
          f"weight={s.cat_weight} duration={s.visit_duration} history={s.history_record}")


listener = api.LocalListener(dev_id, host, key, on_update=on_update,
                             on_lost=lambda: print(time.strftime('%H:%M:%S'), " connection lost, retrying"))
listener.start()
print("Listening. Commands: lock on|off, auto on|off, light on|off, indicator on|off, delay <1-60>, clean, quit")
COMMANDS = {
    "lock on": (api.DP_CHILD_LOCK, True), "lock off": (api.DP_CHILD_LOCK, False),
    "auto on": (api.DP_AUTO_CLEAN, True), "auto off": (api.DP_AUTO_CLEAN, False),
    "clean": (api.DP_CLEAN, "cleaning"),
    "light on": (api.DP_AMBIENT_LIGHT, True), "light off": (api.DP_AMBIENT_LIGHT, False),
    "indicator on": (api.DP_INDICATOR, True), "indicator off": (api.DP_INDICATOR, False),
}
try:
    for line in sys.stdin:
        cmd = line.strip().lower()
        if cmd in ("quit", "exit", "q"):
            break
        parts = cmd.split()
        if len(parts) == 2 and parts[0] == "delay" and parts[1].isdigit():
            COMMANDS[cmd] = (api.DP_CLEAN_DELAY, max(1, min(60, int(parts[1]))))
        if cmd in COMMANDS:
            try:
                listener.send(*COMMANDS[cmd])
                print(f"  sent {cmd}; watch for the box's confirmation above")
            except api.StatusReadError as e:
                print(f"  {e}")
        elif cmd:
            print("  commands: lock on|off, auto on|off, light on|off, indicator on|off, delay <1-60>, clean, quit")
except KeyboardInterrupt:
    pass
finally:
    listener.stop()
    listener.join(10)
