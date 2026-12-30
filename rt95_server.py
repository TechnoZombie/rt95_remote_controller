"""HTTP API for remote control, and a headless runner for machines without a screen.

Traffic is plain HTTP: use it on a trusted LAN or through a VPN, never
port-forwarded to the internet.
"""

from __future__ import annotations

import argparse
import heapq
import hmac
import itertools
import json
import logging
import os
import secrets
import threading
import time
from concurrent.futures import TimeoutError as FutureTimeoutError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

import serial.tools.list_ports

from rt95_core import RadioCore
from rt95_protocol import RT95Key


LOGGER = logging.getLogger("rt95.api")

DEFAULT_API_PORT = 8095
TOKEN_ENV = "RT95_API_TOKEN"
TOKEN_FILE = Path.home() / ".rt95_api_token"
MIN_TOKEN_LENGTH = 8
MAX_BODY_BYTES = 1024

KEYS = {
    **{key: key for key in "0123456789*#"},
    "PA": RT95Key.A_PA, "PB": RT95Key.PB, "PC": RT95Key.PC, "PD": RT95Key.PD,
}


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def load_token(path: Path = TOKEN_FILE) -> str:
    """Use the environment token, else the saved one, else create and save one."""
    token = os.environ.get(TOKEN_ENV, "").strip()
    if not token:
        try:
            token = path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            token = secrets.token_urlsafe(12)
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(token)
    if len(token) < MIN_TOKEN_LENGTH or not token.isascii():
        raise ValueError(
            f"The API token must be at least {MIN_TOKEN_LENGTH} ASCII characters "
            f"(check {TOKEN_ENV} or {path})"
        )
    return token


def available_ports() -> list[dict]:
    return [
        {"device": port.device, "description": port.description}
        for port in sorted(serial.tools.list_ports.comports(), key=lambda item: item.device)
    ]


def _require_connected(core: RadioCore):
    if not core.connected:
        raise ApiError(409, "The radio is not connected")


def _connect(core: RadioCore, body: dict):
    port = body.get("port")
    if port not in [item["device"] for item in available_ports()]:
        raise ApiError(400, "Unknown serial port")
    if core.link != "disconnected":
        raise ApiError(409, f"The radio is {core.link}")
    core.connect_radio(port, remote=True)


def _disconnect(core: RadioCore, body: dict):
    _require_connected(core)
    core.disconnect_radio()


def _key(core: RadioCore, body: dict):
    key = body.get("key")
    if not isinstance(key, str) or key not in KEYS:
        raise ApiError(400, "Unknown key")
    _require_connected(core)
    core.send_key(KEYS[key])


def _toggle_vfo(core: RadioCore, body: dict):
    _require_connected(core)
    core.toggle_vfo()


def _status(core: RadioCore, body: dict):
    _require_connected(core)
    core.request_status()


def _require_memory_ready(core: RadioCore):
    _require_connected(core)
    if core.memory_step_pending:
        raise ApiError(409, "A channel change is already in progress")


def _memory_step(core: RadioCore, body: dict):
    direction = body.get("direction")
    if type(direction) is not int or direction not in (-1, 1):
        raise ApiError(400, "Direction must be 1 or -1")
    _require_memory_ready(core)
    if len(core.memory_channels) < 2:
        raise ApiError(409, "At least two programmed channels are required")
    core.step_memory(direction)


def _memory_select(core: RadioCore, body: dict):
    channel = body.get("channel")
    if type(channel) is not int:
        raise ApiError(400, "Channel must be a number")
    _require_memory_ready(core)
    if channel not in core.memory_channels:
        raise ApiError(409, "That channel is not programmed")
    core.select_memory(channel)


COMMANDS = {
    "/api/connect": _connect,
    "/api/disconnect": _disconnect,
    "/api/key": _key,
    "/api/vfo/toggle": _toggle_vfo,
    "/api/status": _status,
    "/api/memory/step": _memory_step,
    "/api/memory/select": _memory_select,
}


class ApiServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, address reuse lets a second server silently share the port.
    allow_reuse_address = os.name != "nt"

    def __init__(self, address, core: RadioCore, token: str):
        self.core = core
        self.token = token.encode("ascii")
        super().__init__(address, ApiHandler)


class ApiHandler(BaseHTTPRequestHandler):
    server: ApiServer
    server_version = "RT95"
    sys_version = ""
    timeout = 10

    def do_GET(self):
        self._handle(self._get)

    def do_POST(self):
        self._handle(self._post)

    def _get(self):
        core = self.server.core
        if self.path == "/api/state":
            return 200, core.call_remote(core.snapshot)
        if self.path == "/api/ports":
            return 200, {"ports": available_ports()}
        raise ApiError(404, "Not found")

    def _post(self):
        command = COMMANDS.get(self.path)
        if command is None:
            raise ApiError(404, "Not found")
        body = self._read_body()
        core = self.server.core
        core.call_remote(lambda: command(core, body))
        # Accepted only means queued; the state reports what the radio confirmed.
        return 202, {"accepted": True}

    def _read_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError(400, "Invalid Content-Length") from None
        if not 0 <= length <= MAX_BODY_BYTES:
            raise ApiError(413, "Request body too large")
        if not length:
            return {}
        try:
            body = json.loads(self.rfile.read(length))
        except ValueError:
            raise ApiError(400, "Invalid JSON") from None
        if not isinstance(body, dict):
            raise ApiError(400, "A JSON object is required")
        return body

    def _authorised(self) -> bool:
        scheme, _, token = self.headers.get("Authorization", "").partition(" ")
        return scheme == "Bearer" and hmac.compare_digest(
            token.strip().encode("utf-8", "surrogateescape"), self.server.token
        )

    def _handle(self, route):
        try:
            if not self._authorised():
                raise ApiError(401, "Invalid or missing access token")
            status, payload = route()
        except ApiError as exc:
            status, payload = exc.status, {"error": str(exc)}
        except FutureTimeoutError:
            status, payload = 503, {"error": "The controller is busy; command not sent"}
        except Exception:
            LOGGER.exception("API request failed")
            status, payload = 500, {"error": "Internal error"}
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        # Stops clients reusing a socket we are about to close; commands are not retried.
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format, *args):
        LOGGER.debug("%s %s", self.address_string(), format % args)


def add_api_arguments(parser: argparse.ArgumentParser):
    parser.add_argument("--api-host", default="0.0.0.0",
                        help="address to listen on (default: all interfaces)")
    parser.add_argument("--api-port", type=int, default=DEFAULT_API_PORT,
                        help=f"TCP port (default: {DEFAULT_API_PORT})")


def start_api_server(core: RadioCore, host: str, port: int) -> ApiServer:
    server = ApiServer((host, port), core, load_token())
    threading.Thread(target=server.serve_forever, name="RT95-API", daemon=True).start()
    source = TOKEN_ENV if os.environ.get(TOKEN_ENV) else TOKEN_FILE
    LOGGER.info("Remote API listening on %s:%s (access token: %s)",
                host, server.server_port, source)
    return server


class _Variable:
    def __init__(self, value, log: bool = False):
        self._value = value
        self._log = log

    def get(self):
        return self._value

    def set(self, value):
        if self._log and value != self._value:
            LOGGER.info("%s", value)
        self._value = value


class _NoWidget:
    """Stands in for desktop widgets; remote clients render from the snapshot."""

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


class HeadlessRadio(RadioCore):
    """Runs the radio session with a minimal timer loop instead of Tk."""

    def __init__(self):
        self._timers: list = []
        self._cancelled: set[int] = set()
        self._timer_ids = itertools.count(1)
        self.connect_button = self.disconnect_button = self.port_combo = _NoWidget()
        self.memory_down_button = self.memory_up_button = self.memory_list = _NoWidget()
        self.key_buttons: list = []
        self.special_buttons: list = []
        self._init_core()
        self.connection_text = _Variable("Disconnected", log=True)
        self.activity_text = _Variable("Waiting for a client to connect the radio.")
        self.after(0, self._process_ui_events)

    def _variable(self, value):
        return _Variable(value)

    _boolean_variable = _variable

    def _selected_port(self) -> Optional[str]:
        return self.port_text.get() or None

    def after(self, milliseconds: int, callback) -> int:
        timer_id = next(self._timer_ids)
        heapq.heappush(
            self._timers, (time.monotonic() + milliseconds / 1000, timer_id, callback)
        )
        return timer_id

    def after_cancel(self, timer_id: int):
        self._cancelled.add(timer_id)

    def run(self, stop: threading.Event):
        while not stop.is_set():
            while self._timers and self._timers[0][0] <= time.monotonic():
                _, timer_id, callback = heapq.heappop(self._timers)
                if timer_id in self._cancelled:
                    self._cancelled.discard(timer_id)
                    continue
                try:
                    callback()
                except Exception:
                    LOGGER.exception("Controller task failed")
            stop.wait(0.02)

    def shutdown(self):
        self.connected = False
        self.worker_running.clear()
        radio, self.radio = self.radio, None
        if radio is not None:
            radio.disconnect()


def main(argv=None):
    parser = argparse.ArgumentParser(description="RT-95 headless remote control server")
    parser.add_argument("--serial", help="connect to this serial port at startup")
    add_api_arguments(parser)
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    radio = HeadlessRadio()
    server = start_api_server(radio, args.api_host, args.api_port)
    if args.serial:
        radio.connect_radio(args.serial, remote=True)
    try:
        radio.run(threading.Event())
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
        radio.shutdown()


if __name__ == "__main__":
    main()
