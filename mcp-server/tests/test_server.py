import base64
import hashlib
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from mcp.server.mcpserver.exceptions import ToolError
from mcp_server.auth import SCOPE_ADMIN
from mcp_server.pico_client import PicoClient
from mcp_server.server import DISPLAY_CHARSET, build_app, build_server
from tests.helpers import FakeOIDC, make_config, signed_in

EXPECTED_TOOL_NAMES = {
    "set_text",
    "clear_text",
    "set_layout",
    "home",
    "ask_claude",
    "get_state",
    "get_modules",
    "get_max_concurrent_modules",
    "get_layout",
    "get_layouts",
    "get_timezone",
    "save_api_key",
    "save_timezone",
    "set_max_concurrent_modules",
    "save_layout",
    "save_layouts",
    "identify_module",
    "power_down_module",
    "update_module",
    "list_reminders",
    "create_reminder",
    "update_reminder",
    "delete_reminder",
    "dismiss_reminder",
}


async def test_all_expected_tools_are_registered(tmp_path: Path):
    server = build_server(make_config(tmp_path))

    tools = await server.list_tools()

    assert {tool.name for tool in tools} == EXPECTED_TOOL_NAMES


async def test_wifi_tool_is_not_registered(tmp_path: Path):
    server = build_server(make_config(tmp_path))

    tools = await server.list_tools()

    assert "save_wifi" not in {tool.name for tool in tools}


async def test_oauth_metadata_is_exposed(tmp_path: Path):
    app = build_app(make_config(tmp_path))

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/.well-known/oauth-authorization-server")

    assert response.status_code == 200
    metadata = response.json()
    assert metadata["authorization_endpoint"].endswith("/authorize")
    assert metadata["token_endpoint"].endswith("/token")
    assert metadata["registration_endpoint"].endswith("/register")


async def test_dynamic_client_registration_returns_a_client_id(tmp_path: Path):
    app = build_app(make_config(tmp_path))

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/register",
            json={
                "redirect_uris": ["https://claude.example.com/callback"],
                "client_name": "test-client",
            },
        )

    assert response.status_code == 201
    assert response.json()["client_id"]


async def test_mcp_endpoint_accepts_the_configured_public_hostname(tmp_path: Path):
    """Regression test: streamable_http_app() auto-enables DNS-rebinding
    protection when bound to 127.0.0.1, but its default allowlist only covers
    localhost — a request forwarded through a reverse proxy/tunnel under the
    server's real public hostname (config.public_url) must not be rejected
    with 421 Misdirected Request.
    """
    app = build_app(make_config(tmp_path))

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/mcp",
            headers={"Host": "mcp.example.com", "Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        )

    assert response.status_code != 421


async def test_tool_error_surfaces_the_actual_pico_error(tmp_path: Path):
    """Regression test: a failing Pico call must reach the model with its real
    error text, not the generic "Error executing tool <name>" message that
    UnexpectedToolError produces for any exception that isn't a ToolError.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "I2C bus timeout"})

    transport = httpx.MockTransport(handler)
    http_client = httpx.Client(base_url="http://pico.local", transport=transport)
    pico_client = PicoClient("http://pico.local", client=http_client)

    server = build_server(make_config(tmp_path), pico_client=pico_client)

    with pytest.raises(ToolError) as exc_info:
        await server.call_tool("get_state", {})

    message = str(exc_info.value)
    assert "I2C bus timeout" in message
    assert "Pico API error (500)" in message


FIT_ERROR = "Text doesn't fit: the display has rows of 8 and 16 characters, top to bottom."


def recording_server(tmp_path: Path, status: int = 200, body: dict | None = None):
    """A server whose fake Pico records (path, JSON body) and always answers the same."""
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, json.loads(request.read() or b"null")))
        return httpx.Response(status, json=body or {"ok": True, "status": "Displayed: HELLO"})

    http_client = httpx.Client(base_url="http://pico.local", transport=httpx.MockTransport(handler))
    return build_server(make_config(tmp_path), pico_client=PicoClient("http://pico.local", client=http_client)), seen


@pytest.mark.parametrize(
    ("tool", "args", "path", "body"),
    [
        ("set_text", {"text": "HI\nYOU"}, "/api/text", {"text": "HI\nYOU"}),
        ("set_text", {"text": "LUNCH", "line": 2}, "/api/text", {"text": "LUNCH", "line": 2}),
        ("ask_claude", {"prompt": "hi"}, "/api/claude", {"prompt": "hi"}),
        ("ask_claude", {"prompt": "hi", "line": 1}, "/api/claude", {"prompt": "hi", "line": 1}),
        ("clear_text", {}, "/api/text/clear", {}),
        ("clear_text", {"line": 1}, "/api/text/clear", {"line": 1}),
        ("save_layout", {"char_per_row": 16}, "/api/setup/layout", {"char_per_row": 16}),
        ("save_layout", {"row_align": "left"}, "/api/setup/layout", {"row_align": "left"}),
        ("save_layout", {"reminder_line": 0}, "/api/setup/layout", {"reminder_line": 0}),
    ],
)
async def test_tools_send_only_what_was_given(tmp_path: Path, tool, args, path, body):
    server, seen = recording_server(tmp_path)

    with signed_in(SCOPE_ADMIN):  # save_layout is admin-only
        await server.call_tool(tool, args)

    assert seen == [(path, body)]


async def test_save_layout_needs_a_setting(tmp_path: Path):
    server, seen = recording_server(tmp_path)

    with signed_in(SCOPE_ADMIN), pytest.raises(ToolError, match="at least one"):
        await server.call_tool("save_layout", {})

    assert seen == []


@pytest.mark.parametrize(
    ("tool", "args"),
    [("set_text", {"text": "TOO LONG"}), ("create_reminder", {"text": "TOO LONG", "time": "08:00"})],
)
async def test_text_that_does_not_fit_reports_the_rows(tmp_path: Path, tool, args):
    server, _ = recording_server(tmp_path, 400, {"ok": False, "error": FIT_ERROR})

    with pytest.raises(ToolError) as exc_info:
        await server.call_tool(tool, args)

    assert FIT_ERROR in str(exc_info.value)


async def test_geometry_is_explained_where_it_is_returned(tmp_path: Path):
    server, _ = recording_server(tmp_path)

    descriptions = {tool.name: tool.description for tool in await server.list_tools()}

    for name in ("get_state", "get_layout"):
        assert "offset + 1" in descriptions[name]


async def test_set_text_rejects_unsupported_characters(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("set_text should reject before contacting the Pico at all")

    transport = httpx.MockTransport(handler)
    http_client = httpx.Client(base_url="http://pico.local", transport=transport)
    pico_client = PicoClient("http://pico.local", client=http_client)
    server = build_server(make_config(tmp_path), pico_client=pico_client)

    with pytest.raises(ToolError) as exc_info:
        await server.call_tool("set_text", {"text": "HI @ HOME"})

    message = str(exc_info.value)
    assert "@" in message
    assert "supported characters" in message.lower()


async def test_set_text_accepts_lowercase_and_full_charset(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/state":
            return httpx.Response(200, json={"module_count": 40, "char_per_row": -1})
        if request.url.path == "/api/text":
            return httpx.Response(200, json={"ok": True, "status": "ok"})
        raise AssertionError(f"unexpected request path {request.url.path}")

    transport = httpx.MockTransport(handler)
    http_client = httpx.Client(base_url="http://pico.local", transport=transport)
    pico_client = PicoClient("http://pico.local", client=http_client)
    server = build_server(make_config(tmp_path), pico_client=pico_client)

    result = await server.call_tool(
        "set_text", {"text": "hello, world! 72.5 degrees: -3/4 done?"}
    )

    assert result.is_error is False


async def test_set_text_tool_description_lists_the_supported_characters(tmp_path: Path):
    """Regression test: an f-string is NOT a docstring in Python (it's a
    runtime expression, not a compile-time constant), so it silently never
    becomes __doc__ / the tool's MCP description. This caught that mistake
    once already during development -- guard against it recurring.
    """
    server = build_server(make_config(tmp_path))

    tools = await server.list_tools()

    set_text_tool = next(tool for tool in tools if tool.name == "set_text")
    assert set_text_tool.description
    assert DISPLAY_CHARSET in set_text_tool.description


async def test_favicon_is_served(tmp_path: Path):
    app = build_app(make_config(tmp_path), google_oidc=FakeOIDC())

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://mcp.example.com") as client:
        response = await client.get("/favicon.svg")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")


async def test_favicon_ico_is_also_served(tmp_path: Path):
    app = build_app(make_config(tmp_path), google_oidc=FakeOIDC())

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://mcp.example.com") as client:
        response = await client.get("/favicon.ico")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")


async def test_wordmark_is_served(tmp_path: Path):
    app = build_app(make_config(tmp_path), google_oidc=FakeOIDC())

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://mcp.example.com") as client:
        response = await client.get("/wordmark.svg")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")


async def test_login_without_a_pending_request_is_rejected(tmp_path: Path):
    app = build_app(make_config(tmp_path), google_oidc=FakeOIDC())

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://mcp.example.com") as client:
        response = await client.get("/login?request_id=nope")

    assert response.status_code == 400


async def test_admin_page_sends_signed_out_visitors_to_google(tmp_path: Path):
    app = build_app(make_config(tmp_path), google_oidc=FakeOIDC())

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.example.com", follow_redirects=False
    ) as client:
        response = await client.get("/admin")

    assert response.status_code == 302
    assert response.headers["location"].startswith("https://accounts.google.test/")


async def test_full_connector_login_flow_issues_a_working_token(tmp_path: Path):
    app = build_app(make_config(tmp_path), google_oidc=FakeOIDC())
    redirect_uri = "https://claude.example.com/callback"
    verifier = "v" * 64
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.example.com", follow_redirects=False
    ) as client:
        registration = await client.post(
            "/register",
            json={
                "redirect_uris": [redirect_uri],
                "client_name": "test-client",
                "grant_types": ["authorization_code"],
                "token_endpoint_auth_method": "none",
            },
        )
        client_id = registration.json()["client_id"]

        authorize = await client.get(
            "/authorize",
            params={
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "xyz",
            },
        )
        assert authorize.status_code in (302, 307)

        login = await client.get(authorize.headers["location"])
        assert login.status_code == 302
        assert login.headers["location"].startswith("https://accounts.google.test/")
        state = parse_qs(urlparse(login.headers["location"]).query)["state"][0]

        callback = await client.get("/auth/google/callback", params={"code": "google-code", "state": state})
        assert callback.status_code == 302
        final = urlparse(callback.headers["location"])
        assert f"{final.scheme}://{final.netloc}{final.path}" == redirect_uri
        query = parse_qs(final.query)
        assert query["state"] == ["xyz"]

        token = await client.post(
            "/token",
            data={
                "grant_type": "authorization_code",
                "code": query["code"][0],
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "code_verifier": verifier,
            },
        )
        assert token.status_code == 200
        access_token = token.json()["access_token"]

        ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        headers = {"Accept": "application/json, text/event-stream"}
        # ASGITransport does not run the app's lifespan, which is what starts the
        # streamable-HTTP session manager the accepted request reaches after auth.
        async with app.router.lifespan_context(app):
            accepted = await client.post(
                "/mcp", json=ping, headers={**headers, "Authorization": f"Bearer {access_token}"}
            )
            rejected = await client.post(
                "/mcp", json=ping, headers={**headers, "Authorization": "Bearer not-a-real-token"}
            )

    assert accepted.status_code != 401
    assert rejected.status_code == 401
