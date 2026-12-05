# VicLibHoldCheck

Home Assistant custom integration that logs in to your Victorian public library account (the **Libraries Victoria** app, powered by Solus) and tells you when a hold is **ready for pickup**.

> Unofficial. It talks to the same private endpoints the mobile app uses (`Cat.asmx/LoginPreSession` and `Cat.asmx/HoldsGet`). It may break whenever the app or service changes. Personal use only, and keep the poll interval gentle.

> **Status: early / untested.** The login flow was written from one captured request and one captured response. If setup fails, see *Troubleshooting*.

## Install

**HACS (custom repository):** HACS → ⋮ → Custom repositories → add this repo as type *Integration* → install → restart Home Assistant.

**Manual:** copy `custom_components/viclibholdcheck` into your HA `config/custom_components/` and restart.

Then: Settings → Devices & services → Add integration → *Victorian Libraries Hold Check*.

## Setup fields

| Field | Notes |
|---|---|
| Library card number | The barcode on your card |
| PIN | Your library PIN |
| AppID | Body field `AppID` in any request the app makes to `Cat.asmx` (capture with mitmproxy/mitmweb) |
| Locale | Default `en-AU` |

The integration generates its own device ID, logs in, and keeps the resulting session token. When the library rejects the session it logs in again automatically.

**Credentials:** your card number and PIN are stored in Home Assistant's config entry (`.storage`, not encrypted). The login registers a new "device" on your library account, which will appear in the account's device list.

## Entities

- `Holds ready for pickup` (count, attribute `holds` lists them)
- `Holds in transit`
- `Holds placed`
- `Holds total`
- `Earliest pickup deadline` (timestamp, for ready holds)

## Event

When a hold newly becomes ready, the integration fires `viclibholdcheck_hold_ready` with `hold_id`, `title`, `author`, `pickup_location`, `pickup_by`. Notified holds are remembered across restarts.

```yaml
automation:
  - alias: "Library hold ready"
    triggers:
      - trigger: event
        event_type: viclibholdcheck_hold_ready
    actions:
      - action: notify.YOUR_TELEGRAM_NOTIFIER
        data:
          message: >
            📚 {{ trigger.event.data.title }} is ready at
            {{ trigger.event.data.pickup_location }} (pick up by
            {{ trigger.event.data.pickup_by }})
```

## Options

Poll interval: 15–1440 minutes (default 60).

## Troubleshooting

If the login is rejected, Home Assistant stops polling and asks you to re-authenticate (enter the PIN again). It does **not** retry a failed login in a loop, so a bad PIN can't lock your card through repeated attempts.

Assumptions made from the captured traffic, any of which may need adjusting:

- The login response lists accounts under `d.Detail`, and the session token is that account's `AuthToken`, sent as the `x-session` header on later calls.
- `TemplateID` for later calls is the account's `InstitutionAppID`.
- `x-devicesession` / `SessionID` is a client-generated UUID.

Enable debug logging for `custom_components.viclibholdcheck` to see failures.
