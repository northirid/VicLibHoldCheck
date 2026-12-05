# VicLibHoldCheck

Home Assistant custom integration that polls your Victorian public library account (the **Libraries Victoria** app, powered by Solus) and tells you when a hold is **ready for pickup**.

> Unofficial. It talks to the same private endpoint the mobile app uses (`Cat.asmx/HoldsGet`). It may break whenever the app or service changes. Personal use only, and keep the poll interval gentle.

## Install

**HACS (custom repository):** HACS → ⋮ → Custom repositories → add this repo as type *Integration* → install → restart Home Assistant.

**Manual:** copy `custom_components/viclibholdcheck` into your HA `config/custom_components/` and restart.

Then: Settings → Devices & services → Add integration → *Victorian Libraries Hold Check*.

## Getting the values

Proxy the app with mitmproxy/mitmweb, open the app's holds screen, and open the `HoldsGet` request:

| Setup field | Where it comes from |
|---|---|
| User ID | body: `UserID` |
| x-session header | request header `x-session` |
| x-devicesession header | request header `x-devicesession` (same value as body `SessionID`) |
| DeviceID | body: `DeviceID` |
| AppID | body: `AppID` |
| TemplateID | body: `TemplateID` |
| Locale | body: `Locale` (default `en-AU`) |

These are credentials for your library account. They are stored in Home Assistant's config entry; never commit them anywhere.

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

## Session expiry

If the library rejects the session, Home Assistant raises a re-authentication prompt. Capture a fresh `HoldsGet` request from the app and enter the new `x-session` and `x-devicesession`. Polling defaults to every 60 minutes (options: 15–1440).
