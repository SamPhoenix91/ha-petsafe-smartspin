# PetSafe SmartSpin for Home Assistant

> **This is a fork** of
> [tristanwilson111/ha-petsafe-smartspin](https://github.com/tristanwilson111/ha-petsafe-smartspin)
> that adds live push updates, drawer-full / cat / cleaning / lid sensors, local
> cat weight, and controls (child lock, auto clean, display, clean delay, clean
> now). The fork's changes were also AI-created (with Claude) and validated by
> SamPhoenix91 on their own SmartSpin. See the [changelog](CHANGELOG.md).

> **AI transparency (upstream):** This project is **100% AI-created**, with functionality
> validated by **Tristan Wilson** on his own PetSafe SmartSpin. It remains
> experimental; this is not independent certification or vendor endorsement.

See your **PetSafe ScoopFree SmartSpin** in Home Assistant while keeping it paired
with **PetSafe Pet Companion**.

**Local mode:** everything runs over your home network on one persistent
connection (Tuya protocol 3.4), so changes show up within a second. The box
only allows one local connection, so the Companion app falls back to the cloud
while Home Assistant is connected.

**Optional cloud history:** adds last-visit weight, visit duration, visit time,
and recent visits using your existing Companion account.

> **Before you install:** you need the box's IP address, device ID, and local key.
> These are not your PetSafe email and password. If you don't have them, read
> [Getting your connection details](docs/setup.md#getting-your-connection-details)
> first. There is no simple email-and-password-only setup yet.

## What you'll see

**Sensors**
- Drawer full: on from the box's live full flag or a new `garbage_full`
  event; off when the box clears it, on the next event, or via *Mark drawer emptied*
- Cat in box, Cleaning, Lid removed (E2), Error (with active codes)
- Cat weight, Visit duration and Last visit, pushed by the box after each visit
- Operating status, Visits today, Fault bitmap, History record, Clean control
  state, Local connection checked, and a diagnostic Raw data points sensor
- With optional cloud history: last visit weight/duration/time and up to 10
  recent visits (see below)

**Controls**
- Switches: Child lock, Auto clean, Display
- Number: Clean delay (1–60 minutes after a visit)
- Buttons: Clean now (refused while a cat is in the box, during a clean, on an
  error, or when the drawer is full) and Mark drawer emptied (Home Assistant
  only; nothing is sent to the box)

Controls only change state when the box confirms the change.

## Install

You need Home Assistant **2026.7.4 or newer**, HACS, and a SmartSpin reachable on
your home network. Other PetSafe models are not confirmed to work.

1. Open **HACS → menu → Custom repositories**.
2. Add `https://github.com/SamPhoenix91/ha-petsafe-smartspin`.
3. Choose **Integration**, then download **PetSafe SmartSpin**.
4. Restart Home Assistant.

No HACS? Use the [manual installation instructions](docs/setup.md#manual-installation).

## Connect your litter box

1. Open **Settings → Devices & services → Add integration**.
2. Search for **PetSafe SmartSpin**.
3. Choose **Local credentials**.
4. Enter your box's **IP address**, **device ID**, and **local key**.
5. Submit. The integration checks the connection before adding the device.

You do **not** need to reset the box, remove it from Companion, or change apps.

Need help finding those values or fixing a connection error? See the
[setup guide](docs/setup.md).

## Optional: weight, duration, and recent visits

After connecting locally, open the integration's **Configure / Options** button,
turn on **Enable Companion cloud visit history**, and follow the sign-in form.
You need your own [private app profile](docs/application-profile.md) as well as
your Companion login. This is still an advanced setup, not password-only login.

Cloud history uses **one shared request every five minutes**, not a login on each
poll. It saves a sensitive cloud session and private app profile with your
explicit consent, **never your password**. Local mode works without it.
[Cloud setup, privacy, and session renewal](docs/cloud-history.md).

## Advanced setup

Already comfortable with Python and Android app files? The optional
[Companion account setup guide](docs/application-profile.md) explains how to
retrieve a local key using your existing account. It needs a private app profile
as well as your login; it is **not** the beginner setup path.

If that fails, `tools/get_local_key.py` runs the same retrieval outside Home
Assistant and shows which step fails. Use your account's real country code and
region: for example `44` / `eu` for a UK account (the form defaults to `1` / `us`).
`tools/test_listener.py` checks the live connection and controls from a
computer before you install.

## Help and project information

- [Setup and troubleshooting](docs/setup.md)
- [Report a problem with this fork](https://github.com/SamPhoenix91/ha-petsafe-smartspin/issues) — never post passwords, local keys, or app profiles.
- [Security and privacy](SECURITY.md)
- [Development and contributing](CONTRIBUTING.md)
- [License and third-party notices](THIRD_PARTY_NOTICES.md)

Experimental software, tested with two individual SmartSpins (upstream and this fork) and Companion 1.2.9. Not
affiliated with PetSafe, Radio Systems Corporation, Tuya, Home Assistant, or HACS.
Project code is [MIT licensed](LICENSE).
