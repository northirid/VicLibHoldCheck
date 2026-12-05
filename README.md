# VicLibHoldCheck

Home Assistant custom integration that logs in to your Victorian public library account (the **Libraries Victoria** app, powered by Solus) and tells you when a hold is **ready for pickup**.

> Unofficial. It talks to the same private endpoints the mobile app uses (`Cat.asmx`: `LoginPreSession`, `LoginCheckSession`, `HoldsGet`). It may break whenever the app or service changes. Personal use only, and keep the poll interval gentle.

> **Status: early / untested in Home Assistant.** The login flow was reconstructed from captured app traffic. If setup fails, see *Troubleshooting*.

## Install

**HACS (custom repository):** HACS → ⋮ → Custom repositories → add this repo as type *Integration* → install → restart Home Assistant.

**Manual:** copy `custom_components/viclibholdcheck` into your HA `config/custom_components/` and restart.

Then: Settings → Devices & services → Add integration → *Victorian Libraries Hold Check*.

## Setup fields

| Field | Notes |
|---|---|
| Library card number | The barcode on your card |
| PIN | Your library PIN |
| Locale | Default `en-AU` |

**Credentials:** your card number and PIN are stored in Home Assistant's config entry (`.storage`, not encrypted). The login registers a new "device" on your library account, which will appear in the account's device list.

## How it logs in

The same three steps the app uses:

1. `LoginPreSession`: card number + PIN → `AuthToken` (sent as the `x-session` header afterwards).
2. `LoginCheckSession`: `AuthToken` → `SessionID` (sent as `x-devicesession` and `SessionID` afterwards).
3. `HoldsGet`: lists your holds. The `TemplateID` for this call is the account's `InstitutionAppID`.

When the library stops accepting the session (it replies with an empty `{'d': {}}`), the integration logs in again automatically.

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

Failures during setup are logged as warnings under `custom_components.viclibholdcheck` (Settings → System → Logs), including a short, token-redacted preview of the library's reply.

Only your own account's holds are read. Linked family accounts are not included.
