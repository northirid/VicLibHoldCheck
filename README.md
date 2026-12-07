# VicLibHoldCheck

Home Assistant custom integration that logs in to your Victorian public library account (the **Libraries Victoria** app, powered by Solus) and tells you when a hold is **ready for pickup**.

> Unofficial. It talks to the same private endpoints the mobile app uses (`Cat.asmx`: `LoginPreSession`, `LoginCheckSession`, `HoldsGet`). It may break whenever the app or service changes. Personal use only, and keep the poll interval gentle.

> **Status: early.** The login flow was reconstructed from captured app traffic and works for a single account. Linked-account support is newer and less tested.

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

## Linked family accounts

If your account has linked accounts (the app shows everyone's holds after you log in), you don't need one setup per person. Log in with the **main** account, then open the integration's **Configure** and turn on *Include linked family accounts*. Each linked account then appears as its own device with the same sensors.

Turn this on for the main account only. A linked account's own entry would otherwise duplicate the whole family. If you already set up each person separately, keep the main entry, enable the option on it, and delete the others.

The list of linked accounts is re-read from the library on every startup/reload of the integration and every 6 hours, so accounts that are added or removed in the app are picked up (the integration reloads itself to add or remove their devices). This uses the saved session and does not need your PIN. To force it immediately, reload the integration.

If the library refuses to return one linked account's holds, that account is skipped (a warning is logged) and the others keep working. If linked accounts are enabled but the library lists none, a warning says so.

## How it logs in

The same steps the app uses:

1. `LoginPreSession`: card number + PIN → `AuthToken` (sent as the `x-session` header afterwards).
2. `LoginCheckSession`: `AuthToken` → `SessionID` (sent as `x-devicesession` and `SessionID` afterwards) and the list of accounts.
3. `HoldsGet`: lists holds for an account. The `TemplateID` for this call is the account's `InstitutionAppID`. Linked accounts use the same session with their own user id.

When the library stops accepting the session (it replies with an empty `{'d': {}}`), the integration first repeats step 2 with the saved `AuthToken`, and only if that is rejected does it log in again with your card number and PIN.

## Entities (per account)

- `Holds ready for pickup` (count, attribute `holds` lists them)
- `Holds in transit`
- `Holds placed`
- `Holds total`
- `Earliest pickup deadline` (timestamp, for ready holds)

With more than one account, each device is named `Library holds (<first name>)`.

## Event

When a hold newly becomes ready, the integration fires `viclibholdcheck_hold_ready` with `account` (first name), `hold_id`, `title`, `author`, `pickup_location`, `pickup_by`. Notified holds are remembered across restarts.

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
            📚 {{ trigger.event.data.account }}: {{ trigger.event.data.title }}
            is ready at {{ trigger.event.data.pickup_location }}
            (pick up by {{ trigger.event.data.pickup_by }})
```

## Options

- Poll interval: 15–1440 minutes (default 60).
- Include linked family accounts (default off).

## Troubleshooting

If the login is rejected, Home Assistant stops polling and asks you to re-authenticate (enter the PIN again). It does **not** retry a failed login in a loop, so a bad PIN can't lock your card through repeated attempts.

Failures are logged as warnings under `custom_components.viclibholdcheck` (Settings → System → Logs), including a short, token-redacted preview of the library's reply. For more detail, enable debug logging for that logger.
