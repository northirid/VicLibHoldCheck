"""Constants for Victorian Libraries Hold Check."""

DOMAIN = "viclibholdcheck"

ORIGIN = "https://process-m-apac2.sol.us"
BASE_URL = f"{ORIGIN}/v4/Cat.asmx"
HOLDS_URL = f"{BASE_URL}/HoldsGet"
LOGIN_URL = f"{BASE_URL}/LoginPreSession"
CHECK_SESSION_URL = f"{BASE_URL}/LoginCheckSession"

# Built into the Libraries Victoria app (au.com.solus.LibrariesVictoria); the
# same for every user of that app, so it is not asked for in the setup form.
APP_ID = "1c3fdc5a-d172-4cf3-84f9-168b0a79633f"

# Entered by the user
CONF_CARD_NUMBER = "card_number"
CONF_PIN = "pin"
CONF_LOCALE = "locale"

# Options
CONF_SCAN_INTERVAL = "scan_interval"  # minutes
CONF_INCLUDE_LINKED = "include_linked"  # also read linked family accounts

# Generated / derived and kept in the config entry
CONF_APP_ID = "app_id"
CONF_DEVICE_ID = "device_id"
CONF_USER_ID = "user_id"
CONF_TEMPLATE_ID = "template_id"
CONF_SESSION = "session"  # AuthToken, sent as the x-session header
CONF_DEVICE_SESSION = "device_session"  # SessionID from LoginCheckSession
CONF_ACCOUNTS = "accounts"  # [{"user_id": ..., "name": ...}], main account first

DEFAULT_LOCALE = "en-AU"
DEFAULT_SCAN_INTERVAL = 60
MIN_SCAN_INTERVAL = 15
MAX_SCAN_INTERVAL = 1440

APP_PACKAGE = "au.com.solus.LibrariesVictoria"
APP_VERSION = "2026.46"
APP_BUILD = "2026.46.200"
USER_AGENT = "Libraries/2026.46.200 CFNetwork/3896.200.61 Darwin/27.2.0"
LOGIN_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148"
)

ZERO_GUID = "00000000-0000-0000-0000-000000000000"

# Device details the app reports in LoginCheckSession.
DEVICE_INFO = {
    "NetworkType": "WiFi",
    "PlatType": "iOS",
    "PlatVer": "27.2.1",
    "PlatModel": "iPad15,7",
    "ScreenW": 820,
    "ScreenH": 1180,
    "ScreenAW": 820,
    "ScreenAH": 1180,
    "DPR": 2,
    "DName": "iPad",
}

EVENT_HOLD_READY = "viclibholdcheck_hold_ready"
