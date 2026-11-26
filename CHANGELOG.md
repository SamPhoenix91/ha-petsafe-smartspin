# Changelog

## 0.3.0 (fork: SamPhoenix91)

- **Protocol 3.4.** The tested SmartSpin only answers on Tuya protocol 3.4
  (3.5 returns error 914).
- **Live updates.** One persistent local connection receives pushes instead of
  polling, so short-lived flags and push-only data points are no longer missed.
  Reconnects automatically with backoff.
- **Correct data-point map** from the box's Tuya schema: DP 21 is the
  notification bitmap (bit 0 = waste drawer full), DP 22 the fault bitmap
  (optional; absent when there is no fault), DP 102 the last visit
  (u16 seconds + u16 grams).
- **New sensors:** Drawer full, Cat in box, Cleaning, Lid removed (E2) and
  Error binary sensors; local Cat weight, Visit duration and Last visit; a
  diagnostic Raw data points sensor.
- **Controls:** Child lock, Auto clean and Display switches, Clean delay
  (1–60 min), Clean now (refused while a cat is in the box, during a clean, on
  an error, or when the drawer is full), and Mark drawer emptied.
- The local poll-interval option is kept for compatibility but no longer used.
- One-shot status reads keep the single-attempt, no-retry connection behaviour.
- Helper scripts in `tools/`: `get_local_key.py` (step-by-step key retrieval
  with real error messages), `smartspin_probe.py` (schema dump and live
  data-point logger) and `test_listener.py` (live test without HA).

## 0.2.1

- Fix local, reconfiguration, and Companion setup forms failing to render in
  Home Assistant's HTTP API. Keep strict connection validation after submission.
- Add regression checks using the same schema serializer as HA's flow views.

## 0.2.0

- Add optional Companion cloud history: last-visit weight, duration, visit time,
  up to ten recent visits as entity attributes, and a diagnostic cloud-check time.
- Keep cloud history disabled by default. Enable it in the integration options
  with explicit consent to save a sensitive session and private app profile.
  Passwords are never retained.
- Share one cloud history read every five minutes, reuse results during the
  refresh cooldown, back off on transient failures, and stop requests on
  recognized authentication expiry until the session is renewed.
- Allow cloud-session renewal and removal without replacing the local setup.
- Keep cloud failures independent from local sensor availability.
- Rename the local poll timestamp to “Local connection checked” without changing
  its unique ID. It is not a visit timestamp.
- Add an AI-creation disclosure and maintainer-validation notice to the README.
- Bin-full detection, cleaning-completed events, and appliance controls remain
  unsupported.

## 0.1.0

- Initial experimental local read-only integration with six sensors, native UI
  setup, optional one-time Companion local-key bootstrap, and HACS packaging.
