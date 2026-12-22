from __future__ import annotations

import functools
from urllib.parse import urlparse

from pydantic import AnyHttpUrl
from starlette.applications import Starlette

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

from .admin import AdminPage, AdminSessions
from .auth import SCOPE_ADMIN, OAuthProvider
from .config import Config
from .google_oidc import GoogleOIDC
from .login import GoogleLogin
from .pages import favicon, favicon_ico, wordmark
from .pico_client import PicoAPIError, PicoClient, PicoUnreachableError
from .users import UserStore

_LOCAL_HOST_PATTERNS = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
_LOCAL_ORIGIN_PATTERNS = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]

# Must match char_set in firmware/attiny84/split_flap_display_async/split_flap_controller.h
# exactly (that's the hardware's fixed set of physical flaps). The Pico uppercases text
# before display, so lowercase letters are fine here and normalized for this check only.
DISPLAY_CHARSET = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,:-!?/°"

# Every registered tool must appear in exactly one of these sets
# (tests/test_tool_roles.py enforces it), so a new tool can't ship unclassified.
ADMIN_ONLY_TOOLS = frozenset(
    {
        "save_api_key",
        "save_timezone",
        "set_max_concurrent_modules",
        "save_layout",
        "save_layouts",
        "update_module",
    }
)
MANAGER_TOOLS = frozenset(
    {
        "set_text",
        "clear_text",
        "set_layout",
        "home",
        "ask_claude",
        "identify_module",
        "power_down_module",
        "get_state",
        "get_modules",
        "get_max_concurrent_modules",
        "get_layout",
        "get_timezone",
        "get_layouts",
        "list_reminders",
        "create_reminder",
        "update_reminder",
        "delete_reminder",
        "dismiss_reminder",
    }
)


def admin_only(fn):
    """Reject the call unless the caller's token carries the admin scope."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        token = get_access_token()
        if token is None or SCOPE_ADMIN not in token.scopes:
            raise ToolError("This tool requires the admin role.")
        return fn(*args, **kwargs)

    return wrapper


def build_transport_security(config: Config) -> TransportSecuritySettings:
    """Allow the server's real public hostname through the Host-header check.

    The MCP SDK auto-enables DNS-rebinding protection when the ASGI app binds to
    127.0.0.1, but its auto-generated allowlist only covers localhost — any
    request arriving with a different Host header (e.g. forwarded through a
    reverse proxy or tunnel under the server's real hostname) is rejected with
    421 Misdirected Request. This makes the public hostname from `public_url`
    valid too, alongside the SDK's own localhost defaults for local testing.
    """
    public_host = urlparse(config.public_url).hostname or "localhost"
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[public_host, f"{public_host}:*", *_LOCAL_HOST_PATTERNS],
        allowed_origins=[f"https://{public_host}", f"http://{public_host}", *_LOCAL_ORIGIN_PATTERNS],
    )


def _translate_errors(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except PicoUnreachableError as exc:
        raise ToolError(str(exc)) from exc
    except PicoAPIError as exc:
        raise ToolError(f"Pico API error ({exc.status_code}): {exc}") from exc


def _check_text_supported(text: str) -> None:
    """Reject characters the display's physical flaps can't show instead of
    letting the ATtiny84 silently no-op that module (display_char() just
    returns early on an unrecognized character, leaving the module showing
    whatever it showed before — no error surfaces anywhere).
    """
    # "\n" isn't shown: it starts the next row.
    invalid = sorted({c for c in text.upper() if c not in DISPLAY_CHARSET and c != "\n"})
    if invalid:
        raise ToolError(
            f"Text contains characters the display can't show: {''.join(invalid)!r}. "
            f"Supported characters (case-insensitive): {DISPLAY_CHARSET!r}"
        )


WEEKDAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _weekday_numbers(weekdays: list[str] | None) -> list[int] | None:
    """["Mon", "wednesday"] -> [0, 2] (the Pico's 0 = Monday numbering)."""
    if weekdays is None:
        return None
    numbers = []
    for name in weekdays:
        key = name.strip().lower()[:3]
        if key not in WEEKDAY_NAMES:
            raise ToolError(f"Unknown weekday {name!r}; use mon, tue, wed, thu, fri, sat or sun.")
        numbers.append(WEEKDAY_NAMES.index(key))
    return numbers


def _reminder_body(
    text: str,
    time: str,
    repeat: str,
    date: str | None,
    weekdays: list[str] | None,
    duration_minutes: int | None,
    expires: str | None,
) -> dict:
    body: dict = {"text": text, "time": time, "repeat": repeat, "duration": duration_minutes, "expires": expires}
    if date is not None:
        body["start_date"] = date
    numbers = _weekday_numbers(weekdays)
    if numbers is not None:
        body["weekdays"] = numbers
    return body


def build_server(
    config: Config, pico_client: PicoClient | None = None, google_oidc: GoogleOIDC | None = None
) -> MCPServer:
    pico = pico_client or PicoClient(config.pico_base_url)
    users = UserStore(config.users_path, config.admin_email)
    provider = OAuthProvider(config.token_store_path, users)
    oidc = google_oidc or GoogleOIDC(
        config.google_client_id,
        config.google_client_secret,
        f"{config.public_url}/auth/google/callback",
    )
    admin_sessions = AdminSessions()
    google_login = GoogleLogin(provider, oidc, users, admin_sessions, config.public_url)
    admin_page = AdminPage(admin_sessions, users, config.public_url, begin_login=google_login.begin_admin_login)

    mcp = MCPServer(
        "openflap-display",
        auth_server_provider=provider,
        auth=AuthSettings(
            issuer_url=AnyHttpUrl(config.public_url),
            resource_server_url=AnyHttpUrl(f"{config.public_url}/mcp"),
            client_registration_options=ClientRegistrationOptions(enabled=True),
            validate_token_resource=False,
        ),
    )

    @mcp.tool()
    def set_text(text: str, line: int = 0) -> dict:
        """Display the given text on the split-flap display.

        Only these characters are physically available on the flaps
        (case-insensitive, other characters are rejected):
        ' ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,:-!?/°'
        (must match DISPLAY_CHARSET in server.py — kept in sync manually
        since a plain literal here, unlike an f-string, actually becomes
        this tool's __doc__/description)

        line: 0 (default) uses the full screen and replaces whatever was there.
        1 is the TOP row, 2 the one below, and so on: the text covers only that
        row, the current layout stays visible on the others, and it remains
        until clear_text or the next full-screen text. Call get_layout() for
        the rows and their lengths.

        Full-screen text fills the rows from the top and wraps between words by
        itself, so don't pad with spaces or count characters. "\\n" starts the
        next row; a leading "\\n" leaves the top row blank. Text on a single
        line can't contain "\\n". Text that doesn't fit is rejected with the row
        lengths, not truncated: shorten it and retry."""
        _check_text_supported(text)
        return _translate_errors(pico.set_text, text, line)

    @mcp.tool()
    def clear_text(line: int = 0) -> dict:
        """Take text set with set_text(line=...) or ask_claude(line=...) off one
        row (1 is the top row), or off every row when line is 0 or omitted.
        What was underneath shows again. Doesn't affect full-screen text: use
        set_layout to leave that."""
        return _translate_errors(pico.clear_text, line)

    @mcp.tool()
    def set_layout(layout_name: str | None = None) -> dict:
        """Switch the display to layout mode, showing a saved layout template
        (e.g. a clock or date+temperature format). Omit layout_name to
        re-render the currently active layout; pass a name from get_layouts()
        to switch to that one instead. Replaces full-screen text, but text on
        a single line stays (see clear_text)."""
        return _translate_errors(pico.set_layout, layout_name)

    @mcp.tool()
    def home() -> dict:
        """Erase the display: re-home every module and leave all of them blank.
        Also removes text set on single lines and dismisses a showing reminder.
        It stays blank until new text, set_layout, or a reminder that comes due."""
        return _translate_errors(pico.home)

    @mcp.tool()
    def ask_claude(prompt: str, line: int = 0) -> dict:
        """Ask the Pico's own Claude integration to generate and display a
        response to prompt, on the full screen (line 0, default) or on one line
        like set_text."""
        return _translate_errors(pico.ask_claude, prompt, line)

    @mcp.tool()
    def get_state() -> dict:
        """Get the current display state: mode, the text on the flaps, module
        count and rows. text is every row joined in reading order, each padded
        to its length. line_texts lists text set on single lines, and
        reminder the one showing, with its line (0 = full screen).

        rows lists the physical rows, top first: {"line", "length", "offset"}.
        Line 1 is the top row. offset is how many empty columns are left of the
        row, so its first character sits at column offset + 1. Example: rows of
        8 (offset 8) and 16 (offset 0) mean line 1 starts above column 9 of
        line 2. Use it to line things up across rows."""
        return _translate_errors(pico.get_state)

    @mcp.tool()
    def get_modules() -> list:
        """List all detected I2C display modules and their parameters."""
        return _translate_errors(pico.get_modules)

    @mcp.tool()
    def get_max_concurrent_modules() -> dict:
        """Get the max number of modules allowed to move simultaneously."""
        return _translate_errors(pico.get_max_concurrent_modules)

    @mcp.tool()
    def get_layout() -> dict:
        """Get the display's physical shape — not the content layout templates,
        see get_layouts for those.

        rows lists the physical rows, top first: {"line", "length", "offset"}.
        Line 1 is the top row. offset is how many empty columns are left of the
        row, so its first character sits at column offset + 1. Example: rows of
        8 (offset 8) and 16 (offset 0) mean line 1 starts above column 9 of
        line 2. Use it to line things up across rows.
        row_align is where a shorter top row sits (left, center or right), and
        reminder_line the line every reminder shows on (0 = full screen)."""
        return _translate_errors(pico.get_layout)

    @mcp.tool()
    def get_timezone() -> dict:
        """Get the display's configured IANA timezone."""
        return _translate_errors(pico.get_timezone)

    @mcp.tool()
    @admin_only
    def save_api_key(key: str) -> dict:
        """Set the Claude API key the Pico uses for its own /api/claude integration."""
        return _translate_errors(pico.save_api_key, key)

    @mcp.tool()
    @admin_only
    def save_timezone(zone: str) -> dict:
        """Set the display's IANA timezone (e.g. 'America/New_York')."""
        return _translate_errors(pico.save_timezone, zone)

    @mcp.tool()
    @admin_only
    def set_max_concurrent_modules(max_concurrent: int) -> dict:
        """Set the max number of modules allowed to move simultaneously."""
        return _translate_errors(pico.set_max_concurrent_modules, max_concurrent)

    @mcp.tool()
    @admin_only
    def save_layout(
        char_per_row: int | None = None, row_align: str | None = None, reminder_line: int | None = None
    ) -> dict:
        """Change the display's physical row settings. Pass only what should
        change; give at least one.
        - char_per_row: modules per row; -1 keeps every module on a single row.
        - row_align: where a shorter top row physically sits: "left", "center"
          or "right".
        - reminder_line: the line every reminder shows on (1 is the top row),
          or 0 for the full screen.
        Not the content layout templates, see save_layouts for those."""
        given = {"char_per_row": char_per_row, "row_align": row_align, "reminder_line": reminder_line}
        settings = {key: value for key, value in given.items() if value is not None}
        if not settings:
            raise ToolError("Give at least one of char_per_row, row_align or reminder_line.")
        return _translate_errors(pico.save_layout, settings)

    @mcp.tool()
    def get_layouts() -> dict:
        """List saved content layout templates (name, template string,
        alignment, and whether it fits the display) and which one is active. A
        template mixes literal text with placeholders like {hours:02}{minutes:02} — see
        save_layouts for the syntax."""
        return _translate_errors(pico.get_layouts)

    @mcp.tool()
    @admin_only
    def save_layouts(layouts: list[dict], active_layout: str | None = None) -> dict:
        """Replace the whole catalog of content layout templates in one call.
        layouts is a list of {"name": str, "template": str, "align": str}
        objects — at least one is required, names must be unique and
        non-empty. align is optional: "left" (default), "center" or "right",
        and positions the rendered text within each display row when it is
        shorter than the row (an odd leftover space goes on the right when
        centering). Omitting align on an existing layout resets it to left.
        Template placeholder syntax: {field} (natural width), {field:N}
        (space-padded/truncated to width N), {field:0N} (zero-padded).
        Available fields: month, month_name (JAN..DEC), day, year (width 2 or 4 only), hours,
        hours12, minutes, ampm, weekday, temperature_f, temperature_c, humidity,
        wind_mph, wind_kmh, wind_deg, wind_dir (compass, e.g. NNE), condition
        (e.g. CLR, RAIN, SNOW, TSTM), and indoor BME280 readings indoor_temp_f,
        indoor_temp_c, indoor_humidity, pressure_hpa (hPa).
        Example: "{month:02}/{day:02}/{year:2} {temperature_f:3}°F".
        The text fills the rows from the top and wraps between words by itself;
        "\\n" starts the next row and a leading "\\n" leaves the top row blank,
        e.g. "{hours:02}:{minutes:02}\\n{weekday} {day}". A row left blank is a
        good place for reminders (see reminder_line in save_layout).
        active_layout optionally selects which entry becomes active; if
        omitted, the current active layout is kept if still present,
        otherwise the first entry is used."""
        return _translate_errors(pico.save_layouts, layouts, active_layout)

    @mcp.tool()
    def identify_module(address: int) -> dict:
        """Flash a module's address character so it can be visually identified."""
        return _translate_errors(pico.identify_module, address)

    @mcp.tool()
    def power_down_module(address: int) -> dict:
        """De-energize a single module's stepper coils immediately."""
        return _translate_errors(pico.power_down_module, address)

    @mcp.tool()
    @admin_only
    def update_module(address: int, new_address: int, speed: int, offset: int) -> dict:
        """Update a module's I2C address, speed, and offset calibration."""
        return _translate_errors(pico.update_module, address, new_address, speed, offset)

    @mcp.tool()
    def list_reminders() -> dict:
        """List scheduled reminders with their next fire time ("next", device-local
        YYYY-MM-DD HH:MM) and whether each is on the display right now ("active")."""
        return _translate_errors(pico.get_reminders)

    @mcp.tool()
    def create_reminder(
        text: str,
        time: str,
        repeat: str = "once",
        date: str | None = None,
        weekdays: list[str] | None = None,
        duration_minutes: int | None = None,
        expires: str | None = None,
    ) -> dict:
        """Schedule a reminder that shows at a set time, then gives the display
        back to whatever was showing before. All reminders use the display's
        reminder_line (see get_layout); one too long for that line, or
        containing "\\n", takes the full screen.

        All times are the DEVICE's local time (see get_timezone), not UTC.
        - text: what to show; same characters, wrapping and limit as full-screen
          set_text.
        - time: "HH:MM", 24-hour.
        - repeat: "once" | "daily" | "weekly" | "monthly" | "yearly".
        - date: "YYYY-MM-DD", default today. For once it is THE date; for
          daily/weekly the first allowed date; for monthly its day-of-month is
          the anchor (months without that day are skipped); for yearly its
          month and day are the anchor (Feb 29 only fires in leap years).
        - weekdays: required for weekly, e.g. ["mon", "wed", "fri"].
        - duration_minutes: 1-1440. Omit to keep it up until dismissed, the
          next occurrence, or expiry, whichever comes first.
        - expires: optional "YYYY-MM-DD HH:MM"; after it the reminder never
          fires again and is deleted.
        Set the time when it should appear, e.g. 09:30 for a 10:00
        appointment you want 30 minutes' notice of."""
        _check_text_supported(text)
        body = _reminder_body(text, time, repeat, date, weekdays, duration_minutes, expires)
        return _translate_errors(pico.create_reminder, body)

    @mcp.tool()
    def update_reminder(
        reminder_id: str,
        text: str,
        time: str,
        repeat: str = "once",
        date: str | None = None,
        weekdays: list[str] | None = None,
        duration_minutes: int | None = None,
        expires: str | None = None,
    ) -> dict:
        """Replace an existing reminder's whole schedule (same fields and rules as
        create_reminder; reminder_id comes from list_reminders). Any field you
        omit is reset to its default, so pass every field you want to keep.
        Updating also clears a dismissal, so an edited reminder that is
        currently in its window shows again."""
        _check_text_supported(text)
        body = _reminder_body(text, time, repeat, date, weekdays, duration_minutes, expires)
        return _translate_errors(pico.update_reminder, reminder_id, body)

    @mcp.tool()
    def delete_reminder(reminder_id: str) -> dict:
        """Delete a reminder (reminder_id from list_reminders)."""
        return _translate_errors(pico.delete_reminder, reminder_id)

    @mcp.tool()
    def dismiss_reminder(reminder_id: str | None = None) -> dict:
        """Take a reminder off the display now. Omit reminder_id to dismiss the one
        currently showing. Only this occurrence is dismissed; a recurring
        reminder still fires next time."""
        return _translate_errors(pico.dismiss_reminder, reminder_id)

    mcp.custom_route("/login", methods=["GET"])(google_login.login)
    mcp.custom_route("/auth/google/callback", methods=["GET"])(google_login.callback)
    mcp.custom_route("/admin", methods=["GET"])(admin_page.show)
    mcp.custom_route("/admin/invite", methods=["POST"])(admin_page.invite)
    mcp.custom_route("/admin/remove", methods=["POST"])(admin_page.remove)
    mcp.custom_route("/admin/logout", methods=["POST"])(admin_page.logout)
    mcp.custom_route("/favicon.svg", methods=["GET"])(favicon)
    mcp.custom_route("/favicon.ico", methods=["GET"])(favicon_ico)
    mcp.custom_route("/wordmark.svg", methods=["GET"])(wordmark)

    return mcp


def build_app(config: Config, google_oidc: GoogleOIDC | None = None) -> Starlette:
    return build_server(config, google_oidc=google_oidc).streamable_http_app(
        transport_security=build_transport_security(config)
    )
