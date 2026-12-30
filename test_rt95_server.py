import json
import threading
import unittest
from http.client import HTTPConnection
from types import SimpleNamespace
from unittest.mock import Mock, patch

from rt95_protocol import RT95LiveState
from rt95_server import ApiServer, HeadlessRadio


TOKEN = "test-token-123"


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.radio = HeadlessRadio()
        self.stop = threading.Event()
        self.loop = threading.Thread(target=self.radio.run, args=(self.stop,))
        self.loop.start()
        self.server = ApiServer(("127.0.0.1", 0), self.radio, TOKEN)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.stop.set()
        self.loop.join(timeout=2)

    def request(self, method, path, body=None, token=TOKEN):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def fake_connection(self):
        def apply():
            self.radio.radio = SimpleNamespace(connected=True)
            self.radio.connected = True
            self.radio.link = "connected"
            self.radio.memory_channels = (1, 5)
        self.radio.call_remote(apply)

    def queued_commands(self):
        return self.radio.call_remote(lambda: list(self.radio.command_queue.queue))

    def test_a_second_server_cannot_share_the_port(self):
        with self.assertRaises(OSError):
            ApiServer(("127.0.0.1", self.server.server_port), self.radio, TOKEN)

    def test_replies_tell_clients_not_to_reuse_the_socket(self):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            connection.request("GET", "/api/state", headers={"Authorization": f"Bearer {TOKEN}"})
            self.assertEqual(connection.getresponse().getheader("Connection"), "close")
        finally:
            connection.close()

    def test_every_request_needs_the_token(self):
        for token in (None, "wrong-token", "tökén"):
            self.assertEqual(self.request("GET", "/api/state", token=token)[0], 401)
            self.assertEqual(
                self.request("POST", "/api/key", '{"key": "1"}', token=token)[0], 401
            )

    def test_commands_are_rejected_while_disconnected(self):
        status, state = self.request("GET", "/api/state")
        self.assertEqual((status, state["link"]), (200, "disconnected"))
        self.assertEqual(self.request("POST", "/api/key", '{"key": "1"}')[0], 409)
        self.assertEqual(self.queued_commands(), [])

    def test_valid_commands_are_queued_and_invalid_ones_are_not(self):
        self.fake_connection()
        for path, body in (
            ("/api/key", '{"key": "#"}'),
            ("/api/vfo/toggle", None),
            ("/api/memory/select", '{"channel": 5}'),
        ):
            self.assertEqual(self.request("POST", path, body)[0], 202, path)
        for path, body, expected in (
            ("/api/key", '{"key": "Z"}', 400),
            ("/api/key", "not json", 400),
            ("/api/key", "[1]", 400),
            ("/api/memory/step", '{"direction": true}', 400),
            ("/api/memory/step", '{"direction": 1}', 409),
            ("/api/key", "x" * 2000, 413),
            ("/api/unknown", None, 404),
        ):
            self.assertEqual(self.request("POST", path, body)[0], expected, body)
        self.assertEqual(
            self.queued_commands(),
            [("key", "#"), ("toggle_vfo", None), ("memory_select", 5)],
        )

    def test_connect_only_accepts_listed_ports_and_never_opens_a_dialog(self):
        ports = [{"device": "COM9", "description": "cable"}]
        with patch("rt95_server.available_ports", return_value=ports), \
                patch("rt95_core.RT95Protocol") as protocol:
            protocol.return_value.connect.side_effect = OSError("busy")
            self.assertEqual(
                self.request("POST", "/api/connect", '{"port": "/etc/passwd"}')[0], 400
            )
            self.radio._report_connect_failure = Mock()
            self.assertEqual(self.request("POST", "/api/connect", '{"port": "COM9"}')[0], 202)
            for _ in range(100):
                state = self.request("GET", "/api/state")[1]
                if state["activity"].startswith("Connection failed"):
                    break
                self.stop.wait(0.02)
        self.assertEqual(state["link"], "disconnected")
        self.assertEqual(state["activity"], "Connection failed: busy")
        self.radio._report_connect_failure.assert_not_called()

    def test_state_mirrors_channels_and_memories(self):
        self.fake_connection()

        def apply():
            self.radio.channel_names[5] = "LOCAL"
            self.radio.vfo_text.set("A")
            self.radio._display_live_state(RT95LiveState(5, None))

        self.radio.call_remote(apply)
        state = self.request("GET", "/api/state")[1]
        self.assertEqual(state["screens"]["A"]["channel"], "005 - LOCAL")
        self.assertEqual(state["screens"]["B"]["channel"], "VFO")
        self.assertEqual(state["active_memory"], 5)
        self.assertEqual(state["memories"],
                         [{"channel": 1, "name": None}, {"channel": 5, "name": "LOCAL"}])

    def test_timed_out_action_never_runs_late(self):
        idle = HeadlessRadio()
        action = Mock()
        with self.assertRaises(TimeoutError):
            idle.call_remote(action, timeout=0.01)
        idle._process_ui_events()
        action.assert_not_called()


if __name__ == "__main__":
    unittest.main()
