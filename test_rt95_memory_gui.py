import queue
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from rt95_gui import RT95GUI, STATUS_POLL_SECONDS
from rt95_protocol import RT95LiveState


class MemoryGuiTests(unittest.TestCase):
    def test_connection_event_starts_scan_and_schedules_status_poll(self):
        radio = SimpleNamespace(port="COM6")
        events = queue.Queue()
        gui = SimpleNamespace(
            ui_events=events, channel_names={}, live_state=None,
            memory_scan_text=Mock(), connection_text=Mock(),
            identity_text=Mock(), settings_text=Mock(),
            detail_a_text=Mock(), detail_b_text=Mock(),
            connect_button=Mock(), disconnect_button=Mock(), port_combo=Mock(),
            _set_keypad_state=Mock(), _update_memory_buttons=Mock(),
            activity_text=Mock(), after=Mock(return_value="timer"),
            status_request_pending=False, _command_worker=Mock(),
            _periodic_status_poll=Mock(), _process_ui_events=Mock(),
        )
        gui._enqueue_status_request = lambda: RT95GUI._enqueue_status_request(gui)
        gui._schedule_status_poll = lambda: RT95GUI._schedule_status_poll(gui)
        gui._handle_connected = lambda value: RT95GUI._handle_connected(gui, value)
        events.put(("connected", radio))
        with patch("rt95_core.threading.Thread") as thread:
            RT95GUI._process_ui_events(gui)
        thread.return_value.start.assert_called_once_with()
        self.assertEqual(gui.command_queue.get_nowait(), ("status", None))
        self.assertEqual(gui.command_queue.get_nowait(), ("identify", None))
        self.assertEqual(gui.command_queue.get_nowait(), ("scan_bitmap", (0, b"")))
        gui.after.assert_any_call(int(STATUS_POLL_SECONDS * 1000), gui._periodic_status_poll)
        self.assertEqual(gui.status_poll_after_id, "timer")

    def test_channel_labels_use_names_when_available(self):
        gui = SimpleNamespace(
            channel_names={32: "LOCAL", 3: ""},
            channel_a_text=Mock(), channel_b_text=Mock(),
        )
        RT95GUI._display_live_state(gui, RT95LiveState(32, 3))
        gui.channel_a_text.set.assert_called_with("032 - LOCAL")
        gui.channel_b_text.set.assert_called_with("003")
        RT95GUI._display_live_state(gui, RT95LiveState(None, 200))
        gui.channel_a_text.set.assert_called_with("VFO")
        gui.channel_b_text.set.assert_called_with("200")

    def test_scan_yields_to_queued_key_commands(self):
        running = threading.Event()
        running.set()
        tasks = queue.Queue()
        radio = SimpleNamespace(
            connected=True, read_block=Mock(return_value=bytes(16)),
            send_key=Mock(side_effect=lambda key: running.clear()),
        )
        gui = SimpleNamespace(
            radio=radio, worker_running=running, command_queue=tasks,
            ui_events=queue.Queue(), _key_label=lambda key: key,
        )
        tasks.put(("scan_bitmap", (0, b"")))
        tasks.put(("key", "3"))
        RT95GUI._command_worker(gui)
        radio.read_block.assert_called_once_with(0x1940)
        radio.send_key.assert_called_once_with("3")
        self.assertEqual(tasks.get_nowait()[0], "scan_bitmap")

    def test_disconnect_stops_scan_after_inflight_read(self):
        running = threading.Event()
        running.set()
        tasks = queue.Queue()
        events = queue.Queue()

        def finish_after_disconnect(address):
            running.clear()
            return bytes(16)

        radio = SimpleNamespace(connected=True, read_block=Mock(side_effect=finish_after_disconnect))
        gui = SimpleNamespace(
            radio=radio, worker_running=running, command_queue=tasks, ui_events=events,
        )
        tasks.put(("scan_bitmap", (0, b"")))
        RT95GUI._command_worker(gui)
        self.assertTrue(tasks.empty())
        self.assertTrue(events.empty())

    def test_scan_reads_only_programmed_channel_names(self):
        bitmap = bytearray(32)
        bitmap[0] = 1
        bitmap[24] = 0x80
        running = threading.Event()
        running.set()
        tasks = queue.Queue()
        events = queue.Queue()
        radio = SimpleNamespace(
            connected=True,
            read_block=Mock(side_effect=[bytes(bitmap[:16]), bytes(bitmap[16:])]),
            read_channel_name=Mock(side_effect=["FIRST", "LAST"]),
        )
        gui = SimpleNamespace(
            radio=radio, worker_running=running, command_queue=tasks, ui_events=events,
        )
        tasks.put(("scan_bitmap", (0, b"")))
        worker = threading.Thread(target=RT95GUI._command_worker, args=(gui,))
        worker.start()
        try:
            received = [events.get(timeout=2) for _ in range(6)]
        finally:
            running.clear()
            tasks.put(None)
            worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(radio.read_block.call_args_list, [call(0x1940), call(0x1950)])
        self.assertEqual(radio.read_channel_name.call_args_list, [call(1), call(200)])
        self.assertEqual(received, [
            ("programmed_channels", radio, (1, 200)),
            ("scan_progress", radio, 0, 2),
            ("channel_name", radio, 1, "FIRST"),
            ("scan_progress", radio, 1, 2),
            ("channel_name", radio, 200, "LAST"),
            ("scan_progress", radio, 2, 2),
        ])

    def test_failed_scan_is_reported(self):
        running = threading.Event()
        running.set()
        tasks = queue.Queue()
        events = queue.Queue()
        radio = SimpleNamespace(
            connected=True, read_block=Mock(side_effect=TimeoutError("no response")),
        )
        gui = SimpleNamespace(
            radio=radio, worker_running=running, command_queue=tasks, ui_events=events,
        )
        tasks.put(("scan_bitmap", (0, b"")))
        tasks.put(None)
        RT95GUI._command_worker(gui)
        self.assertEqual(events.get_nowait(), ("scan_error", radio, "no response"))

    def test_name_arrival_refreshes_selected_channel_and_ignores_old_radio(self):
        radio = object()
        old_radio = object()
        events = queue.Queue()
        gui = SimpleNamespace(
            radio=radio, connected=True, ui_events=events, channel_names={},
            live_state=RT95LiveState(32, None), channel_a_text=Mock(),
            channel_b_text=Mock(), memory_scan_text=Mock(), after=Mock(),
            memory_list=Mock(),
        )
        gui._display_live_state = lambda state: RT95GUI._display_live_state(gui, state)
        gui._process_ui_events = Mock()
        events.put(("channel_name", old_radio, 32, "OLD"))
        events.put(("channel_name", radio, 32, "LOCAL"))
        events.put(("scan_progress", radio, 1, 1))
        RT95GUI._process_ui_events(gui)
        self.assertEqual(gui.channel_names, {32: "LOCAL"})
        gui.channel_a_text.set.assert_called_once_with("032 - LOCAL")
        gui.memory_scan_text.set.assert_called_once_with("Memory names: loaded 1 channel(s)")

    def test_live_state_error_from_old_connection_is_ignored(self):
        radio = object()
        events = queue.Queue()
        gui = SimpleNamespace(
            radio=radio, connected=True, ui_events=events,
            live_state=RT95LiveState(32, None), channel_a_text=Mock(),
            channel_b_text=Mock(), detail_a_text=Mock(), detail_b_text=Mock(),
            activity_text=Mock(), after=Mock(),
            _process_ui_events=Mock(),
        )
        events.put(("live_state_error", "old error", object()))
        RT95GUI._process_ui_events(gui)
        self.assertEqual(gui.live_state, RT95LiveState(32, None))
        gui.channel_a_text.set.assert_not_called()
        events.put(("live_state_error", "current error", radio))
        RT95GUI._process_ui_events(gui)
        self.assertIsNone(gui.live_state)
        gui.channel_a_text.set.assert_called_once_with("Unavailable")


if __name__ == "__main__":
    unittest.main()
